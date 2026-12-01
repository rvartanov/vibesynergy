"""Grounded knowledge-base changes without approval (#236).

A change from a trusted author (the athlete's own agent or the primary AI coach) applies at
once when the athlete asked for it (``requested_by_athlete`` with ``request_ref``) or when
it names its basis (a KB source, his own data, a setting). It then is an entry of the same
model as a plan revision (``change_entry``): a feed entry and a notice with a short diff, the
reason and its basis, an undo ("Herstellen") and comments the AI coach reads. Anything else
waits for the athlete, as before. Synthetic data only.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from test_coach_runner import DAY, FakeModel, done, enable, mail, rt, tool_use  # noqa: F401

from vibesynergy import alerts, i18n
from vibesynergy.coach_runner import context, runner
from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.mcp import roles
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import change_entry, knowledge, plan_model, plan_revision
from vibesynergy.store import db
from vibesynergy.store.schema import coach_decision_log, kb_proposal

PRIMARY = "client:coach-runner"  # the AI coach inside VibeSynergy is the primary by default
ADVISORY = "client:second-opinion"
HEADERS = {"x-vibesynergy": "portal"}
BODY = "# Herstel\n\nNa een harde training een rustige dag.\nSlaap telt mee.\nDrink genoeg."
NEW_BODY = "# Herstel\n\nNa een harde training twee rustige dagen.\nSlaap telt mee.\nDrink genoeg."
SOURCE = {"kind": "source", "source_id": "src-example-1", "detail": "review of recovery days"}


def _article(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="evidence-recovery",
        author="user",
        title="Herstel na harde trainingen",
        body_md=BODY,
        topic="recovery",
        rules=[{"id": "REC-1", "text": "Na hard volgt rustig.", "grade": "B"}],
        sources=[{"id": "src-example-1", "citation": "Example A. Recovery days. 2020."}],
    )


def _propose(runtime, *, author: str = PRIMARY, body: str = NEW_BODY, **grounds: Any):
    return knowledge.propose_change(
        runtime.engine,
        kind="article",
        target="evidence-recovery",
        rationale="Twee rustige dagen na een harde training past beter bij de bron.",
        author=author,
        changes={"body_md": body},
        **grounds,
    )


def _feed(runtime) -> list[dict[str, Any]]:
    with runtime.engine.connect() as conn:
        rows = conn.execute(
            select(coach_decision_log).where(coach_decision_log.c.entry_type == "kb_change")
        ).mappings()
        return [dict(r) for r in rows]


# --- what applies at once and what waits ------------------------------------------------------


def test_a_primary_change_with_a_basis_applies_with_entry_undo_and_comment(runtime) -> None:
    _article(runtime)
    proposal = _propose(runtime, basis=SOURCE)
    assert proposal["status"] == "applied" and proposal["decided_by"] == knowledge.GROUNDED
    grounds = proposal["grounds"]
    assert grounds["applied"] is True and grounds["basis"]["source_id"] == "src-example-1"
    article = knowledge.get_article(runtime.engine, "evidence-recovery")
    assert article["body_md"] == NEW_BODY and article["author"] == PRIMARY
    # One entry, in the shared shape: the changed lines only, the reason, the basis.
    entry = change_entry.get(runtime.engine, "kb_change", grounds["change_id"])
    assert entry["subject"] == "kb_change" and entry["status"] == "applied"
    assert entry["title"] == "Herstel na harde trainingen"
    assert entry["undo"] == {"available": True}
    assert entry["cause"]["basis"]["kind"] == "source"
    [field] = entry["diff"]["fields"]
    assert [(line["op"], line["text"]) for line in field["lines"]] == [
        ("del", "Na een harde training een rustige dag."),
        ("add", "Na een harde training twee rustige dagen."),
    ]
    # On the coach feed: "Kennisbank aangepast: …" with the reason.
    [feed] = _feed(runtime)
    assert feed["text"].startswith("Kennisbank aangepast: Herstel na harde trainingen\nTwee")
    assert feed["meta"]["change"] == {"subject": "kb_change", "id": grounds["change_id"]}
    # A comment, read back.
    change_entry.add_comment(
        runtime.engine, "kb_change", entry["id"], "Liever één dag.", author="user"
    )
    again = change_entry.get(runtime.engine, "kb_change", entry["id"])
    assert [c["text"] for c in again["comments"]] == ["Liever één dag."]
    # Not listed as an editorial fix (#137).
    assert knowledge.editorial_changes(runtime.engine) == []


def test_the_same_change_without_a_basis_stays_a_proposal(runtime) -> None:
    _article(runtime)
    proposal = _propose(runtime)
    assert proposal["status"] == "pending" and proposal["grounds"] is None
    assert knowledge.get_article(runtime.engine, "evidence-recovery")["body_md"] == BODY
    assert _feed(runtime) == []
    assert change_entry.latest(runtime.engine, subject="kb_change") == []


def test_an_advisory_ai_coachs_change_stays_a_proposal(runtime) -> None:
    _article(runtime)
    roles.set_role(runtime.engine, "second-opinion", roles.ADVISORY)
    proposal = _propose(runtime, author=ADVISORY, basis=SOURCE)
    assert proposal["status"] == "pending"
    assert proposal["grounds"]["applied"] is False
    assert proposal["grounds"]["reason"] == "advisory_author"
    assert knowledge.get_article(runtime.engine, "evidence-recovery")["body_md"] == BODY


def test_the_athletes_request_applies_and_the_own_agent_may(runtime) -> None:
    _article(runtime)
    roles.set_role(runtime.engine, "own-agent", roles.OWN)
    proposal = _propose(
        runtime,
        author="client:own-agent",
        requested_by_athlete=True,
        request_ref="'Maak er twee rustige dagen van.'",
    )
    assert proposal["status"] == "applied"
    entry = change_entry.get(runtime.engine, "kb_change", proposal["grounds"]["change_id"])
    assert entry["cause"]["requested_by_athlete"] is True
    assert entry["cause"]["request_ref"].startswith("'Maak er")


@pytest.mark.parametrize(
    ("grounds", "message"),
    [
        ({"requested_by_athlete": True}, "request_ref"),
        ({"requested_by_athlete": True, "request_ref": "  "}, "request_ref"),
        ({"request_ref": "note:1"}, "requested_by_athlete"),
        ({"requested_by_athlete": True, "request_ref": "comment:999"}, "no such comment"),
        ({"basis": {"kind": "feeling"}}, "basis.kind"),
        ({"basis": {"kind": "source", "source_id": "src-missing"}}, "no such KB source"),
        ({"basis": {"kind": "own_data", "metric": "hrv"}}, "basis.period"),
        ({"basis": {"kind": "settings"}}, "basis.setting"),
    ],
)
def test_grounds_of_the_wrong_shape_are_refused(runtime, grounds, message) -> None:
    _article(runtime)
    with pytest.raises(ValueError, match=message):
        _propose(runtime, **grounds)
    with runtime.engine.connect() as conn:
        assert conn.execute(select(kb_proposal)).first() is None


def test_own_data_and_settings_are_a_basis_too(runtime) -> None:
    _article(runtime)
    data = _propose(
        runtime, basis={"kind": "own_data", "metric": "resting heart rate", "period": "6 weeks"}
    )
    assert data["status"] == "applied"
    setting = knowledge.propose_change(
        runtime.engine,
        kind="rule",
        target="REC-1",
        rationale="Volgt uit de gekozen rustdag.",
        author=PRIMARY,
        changes={"text": "Na hard volgt rustig, op de gekozen rustdag."},
        basis={"kind": "settings", "setting": "rest day"},
    )
    assert setting["status"] == "applied"
    marks = knowledge.recent_marks(runtime.engine)
    assert {"article:evidence-recovery", "rule:REC-1"} <= set(marks)


# --- undo ------------------------------------------------------------------------------------


def test_undo_restores_the_previous_version(runtime) -> None:
    _article(runtime)
    change_id = _propose(runtime, basis=SOURCE)["grounds"]["change_id"]
    done = knowledge.revert_change(runtime.engine, change_id, author="user")
    assert done["restored"] == 1
    assert knowledge.get_article(runtime.engine, "evidence-recovery")["body_md"] == BODY
    entry = change_entry.get(runtime.engine, "kb_change", change_id)
    assert entry["status"] == "reverted"
    assert entry["undo"] == {"available": False, "why": "reverted"}
    assert [f["meta"]["action"] for f in _feed(runtime)] == ["kb.change", "kb.change_revert"]
    with pytest.raises(knowledge.KnowledgeError) as found:
        knowledge.revert_change(runtime.engine, change_id, author="user")
    assert found.value.code == "reverted"


def test_undo_waits_when_the_text_changed_again_and_a_new_rule_is_turned_off(runtime) -> None:
    _article(runtime)
    change_id = _propose(runtime, basis=SOURCE)["grounds"]["change_id"]
    knowledge.edit_article(
        runtime.engine,
        "evidence-recovery",
        author="user",
        expected_version=2,
        body_md=NEW_BODY + "\nEigen toevoeging.",
    )
    entry = change_entry.get(runtime.engine, "kb_change", change_id)
    assert entry["undo"] == {"available": False, "why": "changed_since"}
    with pytest.raises(knowledge.KnowledgeError):
        knowledge.revert_change(runtime.engine, change_id, author="user")
    new_rule = knowledge.propose_change(
        runtime.engine,
        kind="rule",
        target="REC-2",
        rationale="Nieuwe regel.",
        author=PRIMARY,
        changes={"text": "Twee harde dagen nooit na elkaar.", "article_slug": "evidence-recovery"},
        basis=SOURCE,
    )
    assert new_rule["status"] == "applied"
    knowledge.revert_change(runtime.engine, new_rule["grounds"]["change_id"], author="user")
    assert knowledge.get_rule(runtime.engine, "REC-2")["rule"]["active"] is False


# --- what the athlete sees --------------------------------------------------------------------


def test_the_notice_says_what_why_and_on_what_basis(runtime) -> None:
    _article(runtime)
    since = knowledge.utc_now() - timedelta(seconds=1)
    _propose(
        runtime, basis={"kind": "own_data", "metric": "resting heart rate", "period": "6 weeks"}
    )
    [found] = alerts._kb_changes(runtime, since)  # pyright: ignore[reportPrivateUsage]
    assert found.kind == "kb_change" and found.link == "#/coach/methods/evidence-recovery"
    [change] = knowledge.kb_changes_since(runtime.engine, since)
    text = alerts.kb_change_text(change, i18n.translator("nl"))
    assert text.startswith("Kennisbank aangepast: Herstel na harde trainingen.")
    assert "Gebaseerd op je eigen data: resting heart rate, 6 weeks." in text
    assert text.endswith("Je kunt het herstellen of er commentaar op geven.")


def test_the_portal_shows_undoes_and_comments_on_a_kb_change(runtime) -> None:
    _article(runtime)
    change_id = _propose(runtime, basis=SOURCE)["grounds"]["change_id"]
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    methods = client.get("/api/knowledge/methods", headers=HEADERS).json()["data"]
    [listed] = methods["changes"]
    assert listed["id"] == change_id and listed["undo"]["available"]
    [article] = methods["groups"]["evidence"]
    assert article["recent_change"]["id"] == change_id
    feed = client.get("/api/coach/feed", headers=HEADERS).json()["data"]["entries"]
    [kb] = [e for e in feed if e["entry_type"] == "kb_change"]
    assert kb["change"]["id"] == change_id
    said = client.post(
        f"/api/changes/kb_change/{change_id}/comments", json={"text": "Mooi."}, headers=HEADERS
    )
    assert said.status_code == 200, said.text
    assert said.json()["data"]["change"]["comments"][0]["text"] == "Mooi."
    undone = client.post(f"/api/changes/kb_change/{change_id}/revert", headers=HEADERS)
    assert undone.status_code == 200, undone.text
    assert undone.json()["data"]["change"]["status"] == "reverted"
    again = client.post(f"/api/changes/kb_change/{change_id}/revert", headers=HEADERS)
    assert again.status_code == 409 and again.json()["error"] == "reverted"
    assert client.post("/api/changes/other/1/revert", headers=HEADERS).status_code == 404
    assert client.post("/api/changes/kb_change/999/revert", headers=HEADERS).status_code == 404
    listed = client.get("/api/changes", headers=HEADERS).json()["data"]["changes"]
    assert [c["subject"] for c in listed] == ["kb_change"]


def test_a_plan_revision_has_the_same_entry_and_actions(runtime) -> None:
    today = knowledge.utc_now().date()
    plan_model.create_plan(
        runtime.engine,
        name="Season",
        start=today,
        end=today + timedelta(days=60),
        reason="new",
        author="athlete",
    )
    monday = today + timedelta(days=14 - today.weekday())
    out = plan_revision.apply(
        runtime.engine,
        reason="Race added: Hometown 10K (B)",
        author="ai-coach",
        cause={"kind": "race"},
        today=today,
        horizon_end=today + timedelta(days=8),
        weeks=[{"monday": monday, "phase": "build", "kind": "load"}],
    )
    ident = out["revision"]
    entry = change_entry.get(runtime.engine, "plan_revision", ident)
    assert set(entry) == set(change_entry.latest(runtime.engine)[0])
    assert entry["diff"]["kind"] == "weeks" and entry["undo"]["available"]
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    feed = client.get("/api/coach/feed", headers=HEADERS).json()["data"]["entries"]
    [plan_entry] = [e for e in feed if (e.get("meta") or {}).get("plan", {}).get("revision")]
    assert plan_entry["change"]["subject"] == "plan_revision"
    said = client.post(
        f"/api/changes/plan_revision/{ident}/comments", json={"text": "Ok."}, headers=HEADERS
    )
    assert said.status_code == 200, said.text
    # The plan revision tools see the comment as before (revision_id).
    assert plan_revision.get(runtime.engine, ident)["comments"][0]["revision_id"] == ident
    assert (
        client.post(f"/api/changes/plan_revision/{ident}/revert", headers=HEADERS).status_code
        == 200
    )
    assert plan_revision.get(runtime.engine, ident)["status"] == "reverted"


# --- the AI coach ---------------------------------------------------------------------------


def test_the_mcp_tool_applies_a_grounded_change_and_reads_the_comment_back(runtime) -> None:
    _article(runtime)
    box = ToolBox(runtime, frozenset(COACH_SCOPES) | {"plan.propose"})
    answer, is_error = box.call(
        "vibesynergy_kb_propose_change",
        {
            "kind": "article",
            "target": "evidence-recovery",
            "rationale": "Past beter bij de bron.",
            "body_md": NEW_BODY,
            "basis": SOURCE,
        },
    )
    assert not is_error, answer
    proposal = json.loads(answer)["data"]
    assert proposal["status"] == "applied"
    change_id = proposal["grounds"]["change_id"]
    comment = change_entry.add_comment(
        runtime.engine, "kb_change", change_id, "Waarom twee?", author="user"
    )
    answer, is_error = box.call("vibesynergy_changes", {"subject": "kb_change"})
    assert not is_error, answer
    [listed] = json.loads(answer)["data"]["changes"]
    assert listed["comments"][0]["text"] == "Waarom twee?"
    answer, is_error = box.call(
        "vibesynergy_change_comment",
        {
            "subject": "kb_change",
            "change_id": change_id,
            "text": "De bron noemt twee dagen.",
            "answer_to": comment["id"],
        },
    )
    assert not is_error, answer
    read = change_entry.get_comment(runtime.engine, comment["id"])
    assert read is not None and read["answer"] == "De bron noemt twee dagen." and read["read_at"]
    # Without grounds the tool says it waits.
    answer, _ = box.call(
        "vibesynergy_kb_propose_change",
        {"kind": "rule", "target": "REC-1", "rationale": "x", "new_text": "Na hard volgt rust."},
    )
    assert json.loads(answer)["data"]["status"] == "pending"


def test_the_kb_task_reads_open_comments_and_marks_them_read(rt, mail) -> None:  # noqa: F811
    enable(rt)
    _article(rt)
    change_id = _propose(rt, basis=SOURCE)["grounds"]["change_id"]
    comment = change_entry.add_comment(rt.engine, "kb_change", change_id, "Te veel?", author="user")
    block = context.BLOCKS["kb_comments"].build(rt, DAY, {})
    assert [c["text"] for c in block] == ["Te veel?"] and block[0]["change_id"] == change_id
    write = {
        "entry_type": "note",
        "summary": "Kennisbank nagekeken.",
        "idempotency_key": runner.entry_key("kb", DAY, DAY.isoformat()),
        "for_date": DAY.isoformat(),
    }
    model = FakeModel(tool_use("vibesynergy_coach_write", write), done())
    result = runner.run(rt, "kb", DAY.isoformat(), DAY, client=model)
    assert result.status == "done", result.error
    first = model.requests[0]["messages"][0]["content"]
    assert "Te veel?" in first
    read = change_entry.get_comment(rt.engine, comment["id"])
    assert read is not None and read["read_at"] and read["read_run_id"] == result.run_id
    assert change_entry.open_comments(rt.engine, subject="kb_change") == []


# --- the migration --------------------------------------------------------------------------


def test_revision_comments_move_to_the_shared_table(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'before.sqlite'}")
    db.upgrade(engine, "0074")
    now = "2026-11-19T08:00:00.000000+00:00"
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO plan_revision (id, plan_id, created_at, author, reason, cause, "
                "status, version, changes, flags) VALUES (7, 'p', :now, 'a', 'r', '{}', "
                "'applied', 2, '{}', '[]')"
            ),
            {"now": now},
        )
        conn.execute(
            text(
                "INSERT INTO plan_revision_comment (id, revision_id, at, author, text, answer) "
                "VALUES (3, 7, :now, 'user', 'Liever rustiger.', 'Gedaan.')"
            ),
            {"now": now},
        )
    db.upgrade(engine)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM change_comment")).mappings().one()
    assert (row["id"], row["subject"], row["subject_id"]) == (3, "plan_revision", 7)
    assert (row["text"], row["answer"]) == ("Liever rustiger.", "Gedaan.")
    # And back: the revision comment returns to its old table.
    cfg = db._alembic_config()  # pyright: ignore[reportPrivateUsage]
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0074")
    with engine.connect() as conn:
        back = conn.execute(text("SELECT revision_id, text FROM plan_revision_comment")).one()
    assert tuple(back) == (7, "Liever rustiger.")
