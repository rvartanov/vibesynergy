"""The independent plan review (#61): one call without tools after the morning advice, whose
findings are checked against the plan it read. The model is a scripted fake; data is synthetic."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select
from test_coach_runner import KEY, FakeModel

from vibesynergy.coach_runner import plan_review, runner, schedule
from vibesynergy.coach_runner import settings as runner_settings
from vibesynergy.query import inbox, knowledge, plan_model
from vibesynergy.query import plan_review as plan_review_q
from vibesynergy.store.schema import coach_run, plan_session

DAY = date(2026, 11, 3)  # a Tuesday
MODEL = {"provider": "anthropic", "model": "claude-haiku-4-5-20251001"}


@pytest.fixture
def rt(runtime):
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True, "tasks": {"plan_review": MODEL}})
    return runtime


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(runner, "_client", lambda rt, client=None, provider="anthropic": fake)
    return fake


@pytest.fixture
def session(rt) -> str:
    plan_model.create_plan(
        rt.engine,
        name="Season",
        start=DAY - timedelta(days=1),
        end=DAY + timedelta(days=26),
        reason="new season",
        author="athlete",
    )
    plan_model.set_week(
        rt.engine, week=1, note="Rustige week", reason="new season", author="athlete"
    )
    return plan_model.set_session(
        rt.engine,
        session_id=None,
        day=DAY + timedelta(days=2),
        name="Duurrit Z2 60'",
        sport="Ride",
        description="Rustig, na de wedstrijd.\n\nMain set\n- 60m 65-75%",
        reason="de wedstrijd is woensdag",
        author="coach",
    )["session_id"]


def answer(*findings: dict, text: str | None = None) -> dict:
    return {
        "content": [{"type": "text", "text": text or json.dumps({"findings": list(findings)})}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 9000, "output_tokens": 120},
    }


def finding(**changes) -> dict:
    return {
        "level": "problem",
        "session_id": None,
        "monday": None,
        "rule": None,
        "found": "De tekst noemt een wedstrijd die er niet meer is.",
        "fix": "Schrijf de tekst opnieuw.",
        **changes,
    }


def review(rt, day: date = DAY):
    return runner.run(rt, "plan_review", day.isoformat(), day, trigger="event")


def shown(rt, day: date = DAY) -> list[str]:
    notices = inbox.inbox(rt, day)["notices"]
    return [f"{n['name']}: {n['found']}" for n in notices if n["kind"] == "plan_review"]


def at(rt, hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=runner.zone(rt))


def due(rt, now: datetime) -> bool:
    return plan_review.due(rt, runner_settings.load(rt), now) is not None


def test_the_review_reads_the_plan_and_its_finding_waits_for_the_athlete(rt, model, session):
    model.script.append(answer(finding(session_id=session)))
    result = review(rt)
    assert result.status == "done", result.error
    request = model.requests[0]
    assert "tools" not in request
    sent = request["messages"][0]["content"]
    assert session in sent and "de wedstrijd is woensdag" in sent
    assert "Je controleert een trainingsplan" in request["system"][0]["text"]
    (message,) = shown(rt)
    assert "Duurrit Z2 60'" in message and "een wedstrijd die er niet meer is" in message
    with rt.engine.connect() as conn:
        row = conn.execute(select(coach_run)).mappings().one()
    assert row["job"] == "plan_review" and row["cost_usd"] > 0 and row["entry_id"] is None


def test_a_finding_goes_once_the_session_changes_or_its_day_passes(rt, model, session):
    monday = (DAY - timedelta(days=1)).isoformat()
    model.script.append(answer(finding(session_id=session), finding(monday=monday, level="look")))
    review(rt)
    assert len(shown(rt)) == 2
    assert len(shown(rt, DAY + timedelta(days=3))) == 1  # the ride has passed, the week not
    assert shown(rt, DAY + timedelta(days=7)) == []
    plan_model.move_session(
        rt.engine,
        session_id=session,
        day=DAY + timedelta(days=4),
        reason="ander weer",
        author="athlete",
    )
    assert shown(rt) == []  # the week's finding goes too: its sessions changed


@pytest.mark.parametrize(
    "wrong",
    [
        {"session_id": "made-up"},
        {"monday": "2027-06-07"},
        {"monday": ["2026-11-02"]},
        {"session_id": {"a": 1}},
        {},  # no place at all
        {"rule": "NOPE-1"},
        {"level": "stop"},
        {"fix": ""},
        {"fix": 5},
        {"found": "Zie plan_session_move."},
        {"found": "x" * 401},
    ],
)
def test_a_finding_that_rests_on_nothing_is_dropped(rt, model, session, wrong):
    base = {} if wrong == {} else {"session_id": session}
    if "monday" in wrong:
        base = {}
    model.script.append(
        answer(finding(**{**base, **wrong}), finding(session_id=session, fix="Goed"))
    )
    assert review(rt).status == "done"
    assert [f["fix"] for f in plan_review_q.open_findings(rt.engine, DAY)] == ["Goed"]


@pytest.mark.parametrize("text", ["Alles prima!", '{"findings": 3}', "[]", '{"findings": [{}]}'])
def test_an_answer_in_another_form_is_a_failed_run(rt, model, session, text):
    model.script.append(answer(text=text))
    assert review(rt).status == "failed"
    assert shown(rt) == [] and not due(rt, at(rt, 12))


def test_a_plan_without_findings_is_a_good_answer(rt, model, session):
    model.script.append(answer(text='```json\n{"findings": []}\n```'))
    assert review(rt).status == "done" and shown(rt) == []


def test_it_runs_after_the_morning_advice_and_only_when_the_plan_changed(rt, model, session):
    assert not due(rt, at(rt, 7, 30)) and due(rt, at(rt, 8, 0))
    assert any(i["job"] == "plan_review" for i in schedule.due_runs(rt, at(rt, 8, 0)))
    model.script.append(answer())
    review(rt)
    with rt.engine.begin() as conn:  # the run's clock is the real one; put it on this day
        conn.execute(
            coach_run.update()
            .where(coach_run.c.job == "plan_review")
            .values(finished_at=at(rt, 8, 1))
        )
    tomorrow = DAY + timedelta(days=1)
    assert not due(rt, at(rt, 9, 0))  # once a day
    assert not due(rt, at(rt, 9, 0, tomorrow))  # nothing changed
    assert due(rt, at(rt, 9, 0, DAY + timedelta(days=8)))  # but look again after a week
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="athlete")
    assert due(rt, at(rt, 9, 0, tomorrow))


def test_without_a_model_a_plan_or_the_switch_nothing_runs(rt, model):
    assert not due(rt, at(rt, 9, 0))  # no plan
    plan_model.create_plan(
        rt.engine, name="S", start=DAY, end=DAY + timedelta(days=27), reason="r", author="athlete"
    )
    assert due(rt, at(rt, 9, 0))
    runner_settings.save(rt, {"tasks": {"plan_review": {"on": False}}})
    assert not due(rt, at(rt, 9, 0)) and review(rt).status == "skipped"
    assert model.requests == []


def test_an_upgrade_does_not_switch_it_on(runtime):
    runner_settings.set_api_key(runtime, KEY)
    runner_settings.save(runtime, {"enabled": True})
    assert not plan_review.ready(runtime, runner_settings.load(runtime))


def test_the_review_changes_nothing_in_the_plan(rt, model, session):
    def rows():
        with rt.engine.connect() as conn:
            return conn.execute(select(plan_session)).all()

    before = rows()
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    assert rows() == before


def test_a_changed_week_note_takes_its_findings_away(rt, model, session):
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    assert len(shown(rt)) == 1
    plan_model.set_week(rt.engine, week=1, note="Zware week", reason="anders", author="athlete")
    assert shown(rt) == []


def test_a_week_finding_goes_when_a_session_leaves_or_a_target_changes(rt, model, session):
    monday = (DAY - timedelta(days=1)).isoformat()

    def found_again(n: int) -> None:
        model.script.append(answer(finding(monday=monday)))
        assert review(rt, DAY + timedelta(days=n)).status == "done"
        assert len(shown(rt)) == 1

    found_again(0)
    plan_model.move_session(
        rt.engine, session_id=session, day=DAY + timedelta(days=9), reason="x", author="athlete"
    )
    assert shown(rt) == []
    found_again(1)
    target = {"week": 1, "sport": "ride", "reason": "x", "author": "athlete"}
    plan_model.set_target(rt.engine, time_s=3600, **target)
    assert shown(rt) == []
    found_again(2)
    plan_model.set_target(rt.engine, **target)  # removed
    assert shown(rt) == []


def test_the_review_uses_the_notes_the_level_and_opens_the_right_week(rt, model, session):
    from vibesynergy.query import coach_prompts, kb_notes

    coach_prompts.seed(rt.engine)
    slug = coach_prompts.slug_for(plan_review.PROMPT)
    kb_notes.add_note(rt.engine, slug, "Let extra op de lange duurloop.", author="athlete")
    level = {"plan_review": {**MODEL, "reasoning": "medium"}}
    runner_settings.save(rt, {"tasks": level})
    model.script.append(answer(finding(session_id=session)))
    assert review(rt).status == "done"
    [request] = model.requests
    assert "Let extra op de lange duurloop." in request["system"][0]["text"]
    assert request["thinking"] == {"type": "enabled", "budget_tokens": 4000}
    assert request["max_tokens"] > plan_review.MAX_TOKENS + 4000
    assert "cache_control" not in request
    [notice] = [n for n in inbox.inbox(rt, DAY)["notices"] if n["kind"] == "plan_review"]
    assert notice["link"].endswith(f"&date={(DAY + timedelta(days=2)).isoformat()}")


def test_a_crash_while_reading_the_answer_keeps_the_cost(rt, model, session, monkeypatch):
    def crash(*_args):
        raise TypeError("odd")

    monkeypatch.setattr(plan_review, "validate", crash)
    model.script.append(answer())
    assert review(rt).status == "failed"
    assert runner.get_run(rt, "plan_review", DAY.isoformat())["cost_usd"] > 0


# --- what the athlete and the AI coach do with a finding -------------------------------------


@pytest.fixture
def api(rt):
    from fastapi.testclient import TestClient

    from vibesynergy.portal.app import create_portal_app

    return TestClient(
        create_portal_app(rt),
        base_url="http://localhost",
        headers={"x-vibesynergy": "portal", "origin": "http://localhost"},
    )


def refs(rt, day: date = DAY) -> list[str]:
    return [f["ref"] for f in plan_review_q.open_findings(rt.engine, day)]


def notices(rt, day: date = DAY) -> list[dict]:
    return [n for n in inbox.inbox(rt, day)["notices"] if n["kind"] == "plan_review"]


def test_an_ignored_finding_can_be_undone_that_day_and_is_gone_the_next(rt, model, session):
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    (ref,) = refs(rt)
    plan_review_q.ignore(rt.engine, DAY, ref)
    plan_review_q.comment(rt.engine, DAY, ref, "  Dat is met opzet zo.  ")
    (item,) = notices(rt)
    assert item["ignored"] and item["comment"] == "Dat is met opzet zo."
    assert notices(rt, DAY + timedelta(days=1)) == []
    plan_review_q.restore(rt.engine, DAY, ref)
    (item,) = notices(rt)
    assert not item["ignored"] and item["comment"] is None
    assert notices(rt, DAY + timedelta(days=1)) != []


def test_the_log_says_what_was_done_without_the_words(rt, model, session):
    from vibesynergy.store.schema import audit_log

    model.script.append(answer(finding(session_id=session)))
    review(rt)
    (ref,) = refs(rt)
    plan_review_q.ignore(rt.engine, DAY, ref)
    plan_review_q.comment(rt.engine, DAY, ref, "Dat is met opzet zo.")
    with rt.engine.connect() as conn:
        rows = conn.execute(select(audit_log).where(audit_log.c.target == ref)).mappings().all()
    assert [r["action"] for r in rows] == ["plan_review.ignore", "plan_review.comment"]
    assert "opzet" not in json.dumps([dict(r) for r in rows], default=str)


def test_only_a_finding_that_still_holds_can_be_ignored_and_only_then_explained(rt, model, session):
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    (ref,) = refs(rt)
    with pytest.raises(LookupError):  # not ignored yet
        plan_review_q.comment(rt.engine, DAY, ref, "Waarom")
    for wrong in ("1-9", "x", "", f"{ref}-0"):
        with pytest.raises(LookupError):
            plan_review_q.ignore(rt.engine, DAY, wrong)
    plan_review_q.ignore(rt.engine, DAY, ref)
    for text in ("  ", "x" * 2001):
        with pytest.raises(ValueError):
            plan_review_q.comment(rt.engine, DAY, ref, text)
    plan_model.skip_session(rt.engine, session_id=session, reason="ziek", author="athlete")
    with pytest.raises(LookupError):
        plan_review_q.restore(rt.engine, DAY, ref)


def test_the_next_reviews_leave_an_ignored_finding_alone(rt, model, session):
    again = finding(session_id=session, found="Andere woorden, zelfde punt.")
    other = finding(monday=(DAY - timedelta(days=1)).isoformat(), found="Iets anders.")
    known = "MADE-1"
    knowledge.upsert_article(
        rt.engine,
        slug="made-up",
        author="user",
        title="Made up",
        topic="synthetic",
        body_md="# Made up",
        rules=[{"id": known, "text": "Rust na een wedstrijd.", "area": "plan"}],
    )
    model.script.append(answer({**again, "rule": known, "found": "Eerst gezegd."}))
    result = review(rt)
    assert result.status == "done", (result.error, known)
    plan_review_q.ignore(rt.engine, DAY, refs(rt)[0])
    plan_review_q.comment(rt.engine, DAY, refs(rt)[0], "Met opzet.")
    for days in (1, 2):  # also the review after the next one
        day = DAY + timedelta(days=days)
        model.script.append(answer({**again, "rule": known}, other))
        assert review(rt, day).status == "done"
        sent = model.requests[-1]["messages"][0]["content"]
        assert "ignored_by_athlete" in sent and "Eerst gezegd." in sent and "Met opzet." in sent
        assert [n["found"] for n in notices(rt, day)] == ["Iets anders."]


def test_the_coach_gets_the_findings_with_the_plan(rt, model, session, monkeypatch):
    from vibesynergy.coach_runner import context
    from vibesynergy.query import coach_brief

    monday = (DAY - timedelta(days=1)).isoformat()
    model.script.append(answer(finding(session_id=session), finding(monday=monday, found="Week.")))
    assert "review" not in context._plan_horizon(rt, DAY, {"task": "morning"})
    review(rt)
    plan_review_q.ignore(rt.engine, DAY, refs(rt)[0])
    plan_review_q.comment(rt.engine, DAY, refs(rt)[0], "Met opzet.")
    first, second = context._plan_horizon(rt, DAY, {"task": "morning"})["review"]
    assert first["found"] == "Week." and "ignored_by_athlete" not in first
    assert second["ignored_by_athlete"] and second["athlete_says"] == "Met opzet."
    assert second["session_id"] == session and second["date"] == "2026-11-05"
    assert coach_brief.today_brief(rt, DAY)["plan_review"] == [first, second]
    # The review itself looks with fresh eyes.
    assert "review" not in context._plan_horizon(rt, DAY, {"task": "plan_review"})


def _changed(rt, when: datetime, times: int, session: str, first: int = 3) -> None:
    from vibesynergy.store.schema import plan_version

    for n in range(times):
        plan_model.move_session(
            rt.engine,
            session_id=session,
            day=DAY + timedelta(days=first + n),
            reason="schuiven",
            author="athlete",
        )
    with rt.engine.begin() as conn:
        conn.execute(plan_version.update().values(created_at=when))  # not the real clock


def test_many_changes_on_one_day_get_one_more_look_when_they_stop(rt, model, session):
    model.script += [answer(), answer()]
    review(rt)
    _changed(rt, at(rt, 11), 2, session)
    assert not due(rt, at(rt, 15))  # two changes wait for tomorrow
    _changed(rt, at(rt, 12), 1, session, first=5)
    assert not due(rt, at(rt, 12, 29)) and due(rt, at(rt, 12, 30))
    item = plan_review.due(rt, runner_settings.load(rt), at(rt, 12, 30))
    assert item["for_date"] == DAY.isoformat() and item["run_key"] != DAY.isoformat()
    assert runner.run(rt, "plan_review", item["run_key"], DAY, trigger="event").status == "done"
    _changed(rt, at(rt, 13), 4, session, first=6)
    assert not due(rt, at(rt, 20))  # twice a day at most


def test_a_failed_review_is_not_tried_again_for_later_changes(rt, model, session):
    model.script.append(answer(text="geen json"))
    assert review(rt).status == "failed"
    _changed(rt, at(rt, 11), 4, session)
    assert not due(rt, at(rt, 15))


def test_the_portal_ignores_undoes_and_takes_a_comment(rt, model, session, api, monkeypatch):
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    (ref,) = refs(rt)
    monkeypatch.setattr(plan_review_q, "open_findings", _on(DAY))
    path = f"/api/plan_review/{ref}"
    done = api.post(f"{path}/ignore", json={})
    assert done.status_code == 200, done.text
    assert done.json()["data"]["item"]["ignored"] is True
    said = api.post(f"{path}/comment", json={"text": "Met opzet."})
    assert said.json()["data"]["item"]["comment"] == "Met opzet."
    assert api.post(f"{path}/comment", json={"text": ""}).status_code == 400
    assert api.post(f"{path}/comment", json=["x"]).status_code == 400
    assert api.post(f"{path}/restore", json={}).json()["data"]["item"]["ignored"] is False
    assert api.post(f"{path}/nothing", json={}).status_code == 404
    assert api.post("/api/plan_review/0-0/ignore", json={}).status_code == 404


def _on(day: date):
    """The portal reads the real clock; the plan here is on a fixed day."""
    real = plan_review_q.open_findings
    return lambda engine, _today: real(engine, day)


def test_ignoring_while_a_review_runs_is_kept_and_its_undo_still_works(rt, model, session):
    model.script.append(answer(finding(session_id=session)))
    review(rt)
    (ref,), (before,) = refs(rt), notices(rt)

    def busy(_request):
        plan_review_q.ignore(rt.engine, DAY, ref)
        plan_review_q.comment(rt.engine, DAY, ref, "Met opzet.")
        return answer(finding(monday=(DAY - timedelta(days=1)).isoformat(), found="Iets anders."))

    model.script.append(busy)
    assert runner.run(rt, "plan_review", "later", DAY, trigger="event").status == "done"
    kept, new = notices(rt)
    assert kept["ignored"] and kept["comment"] == "Met opzet." and not new["ignored"]
    # The page that is still open has the old line: the same finding, found at the same time.
    assert (kept["ref"], kept["at"]) == (ref, before["at"]) and new["ref"] != ref
    assert plan_review_q.restore(rt.engine, DAY, ref)["found"] == before["found"]


def test_a_long_comment_does_not_push_the_plan_out(rt, model, session):
    from vibesynergy.coach_runner import context

    model.script.append(answer(finding(session_id=session)))
    review(rt)
    (ref,) = refs(rt)
    plan_review_q.ignore(rt.engine, DAY, ref)
    plan_review_q.comment(rt.engine, DAY, ref, "x" * 2000)
    found = context._plan_horizon(rt, DAY, {"task": "morning"})
    assert len(found["review"][0]["athlete_says"]) == 300
    assert list(found).index("sessions") < list(found).index("review")
