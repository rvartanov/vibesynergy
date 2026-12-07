"""Knowledge-base read tools for the AI session (#83, #81): every rule text in one call, the
proposals, and the proposal behind each version. Articles, rules and proposals are made up."""

from __future__ import annotations

from typing import Any

import anyio
from alembic import command
from mcp import Client
from sqlalchemy import create_engine, inspect, text

from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import coach_handbook, knowledge
from vibesynergy.store import db


def _call(runtime: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    async def go():
        tokens = set_connection("oa-reader", scopes=frozenset({"read"}), label="Made-up app")
        try:
            async with Client(build_server(runtime)) as session:
                return await session.call_tool(tool, arguments)
        finally:
            reset_connection(tokens)

    result = anyio.run(go)
    assert not result.is_error, result.content
    return result.structured_content["data"]


def _kb(runtime: Any) -> None:
    rules = [
        {"id": f"HRV-{n}", "text": f"Made-up HRV rule {n}.", "grade": "B", "active": True}
        for n in (1, 2, 3)
    ]
    rules.append(
        {"id": "HRV-4", "text": "An inactive made-up rule.", "grade": "C", "active": False}
    )
    knowledge.upsert_article(
        runtime.engine,
        slug="hrv-made-up",
        title="Made-up HRV article",
        body_md="A made-up article about HRV.",
        topic="recovery",
        evidence_grade="B",
        status="active",
        author="client:coach",
        rules=rules,
    )
    knowledge.upsert_article(
        runtime.engine,
        slug="load-made-up",
        title="Made-up load article",
        body_md="A made-up article about load.",
        topic="load",
        evidence_grade="B",
        status="active",
        author="client:coach",
        rules=[{"id": "LOAD-1", "text": "Made-up load rule.", "grade": "A", "active": True}],
    )
    knowledge.upsert_article(
        runtime.engine,
        slug="old-made-up",
        title="An archived made-up article",
        body_md="Archived.",
        topic="load",
        evidence_grade="C",
        status="archived",
        author="client:coach",
        rules=[{"id": "OLD-1", "text": "Out of use.", "grade": "C", "active": True}],
    )


def test_kb_rules_filters_and_names_what_is_missing(runtime) -> None:
    _kb(runtime)
    every = _call(runtime, "vibesynergy_kb_rules")
    assert [r["id"] for r in every["rules"]] == ["HRV-1", "HRV-2", "HRV-3", "LOAD-1"]
    first = every["rules"][0]
    assert first == {
        "id": "HRV-1",
        "text": "Made-up HRV rule 1.",
        "grade": "B",
        "version": 1,
        "article": "hrv-made-up",
        "updated_at": first["updated_at"],
    }
    assert "history" not in first and every["missing"] == []
    by_prefix = _call(runtime, "vibesynergy_kb_rules", prefix="HRV")
    assert [r["id"] for r in by_prefix["rules"]] == ["HRV-1", "HRV-2", "HRV-3"]
    by_article = _call(runtime, "vibesynergy_kb_rules", article="load-made-up")
    assert [r["id"] for r in by_article["rules"]] == ["LOAD-1"]
    by_ids = _call(runtime, "vibesynergy_kb_rules", ids=["LOAD-1", "HRV-4", "OLD-1", "NOPE-9"])
    assert [r["id"] for r in by_ids["rules"]] == ["LOAD-1"]
    assert by_ids["missing"] == ["HRV-4", "OLD-1", "NOPE-9"]  # inactive, archived, unknown
    any_case = _call(runtime, "vibesynergy_kb_rules", ids=["load-1", "hrv-1", "nope-9"])
    assert [r["id"] for r in any_case["rules"]] == ["HRV-1", "LOAD-1"]
    assert any_case["missing"] == ["nope-9"]


def test_the_handbook_carries_rule_text_on_request(runtime) -> None:
    _kb(runtime)
    plain, _ = coach_handbook.handbook(runtime.engine, scopes=set(), include_protocol=False)
    assert "text" not in plain["knowledge"]["rules"][0]
    full, _ = coach_handbook.handbook(
        runtime.engine, scopes=set(), include_protocol=False, include_rule_text=True
    )
    texts = {r["id"]: r["text"] for r in full["knowledge"]["rules"]}
    assert texts["LOAD-1"] == "Made-up load rule."


def test_proposals_are_listed_and_each_version_names_its_proposal(runtime) -> None:
    _kb(runtime)
    waiting = knowledge.propose_change(
        runtime.engine,
        kind="rule",
        target="HRV-2",
        rationale="Say plainly what to do on the day. " * 20,
        author="client:coach",
        changes={"text": "Made-up HRV rule 2, said plainly."},
    )
    other = knowledge.propose_change(
        runtime.engine,
        kind="rule",
        target="LOAD-1",
        rationale="A made-up wording.",
        author="client:coach",
        changes={"text": "Made-up load rule, said again."},
    )
    knowledge.approve_proposal(runtime.engine, other["id"], actor="user")
    listed = _call(runtime, "vibesynergy_kb_proposals")["proposals"]
    assert {p["id"] for p in listed} == {waiting["id"], other["id"]}
    pending = _call(runtime, "vibesynergy_kb_proposals", status="pending")["proposals"]
    assert [p["id"] for p in pending] == [waiting["id"]]
    assert len(pending[0]["rationale"]) <= knowledge.RATIONALE_CUT + 1
    assert pending[0]["summary"].startswith("rule: text: Made-up HRV rule 2")
    by_target = _call(runtime, "vibesynergy_kb_proposals", target="LOAD-1")["proposals"]
    assert [(p["id"], p["status"], p["decided_by"]) for p in by_target] == [
        (other["id"], "approved", "user")
    ]
    rule = _call(runtime, "vibesynergy_kb_get", rule_id="LOAD-1")["rule"]
    first, second = rule["history"]
    assert first["proposal"] is None  # written directly
    assert second["proposal"]["id"] == other["id"]
    assert second["proposal"]["decided_by"] == "user"
    assert second["author"] == "client:coach"  # the version stays the proposer's


def test_migration_0090_links_existing_versions_without_guessing(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'm.sqlite'}")
    at = "2026-11-17T12:00:00.000000+00:00"
    try:
        db.upgrade(engine, "0087")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO kb_article (id, slug, topic, title, body_md, evidence_grade, "
                    "status, version, created_at, updated_at, author) VALUES ('a1', "
                    "'strength-made-up', 'strength', 'T', 'B', 'B', 'active', 1, :at, :at, 'x')"
                ),
                {"at": at},
            )
            for rule, version in (("STR-4", 1), ("STR-4", 2), ("STR-5", 2), ("STR-6", 2)):
                conn.execute(
                    text(
                        "INSERT INTO kb_rule_revision (rule_id, version, article_id, text, "
                        "grade, active, author, created_at) VALUES "
                        "(:rule, :version, 'a1', 'made-up', 'B', 1, 'client:coach', :at)"
                    ),
                    {"rule": rule, "version": version, "at": at},
                )
            # STR-4 v2 came from one approved proposal; STR-5 v2 from a rejected one; two
            # approved proposals claim STR-6 v2, so it is not guessed.
            for ident, target, status in (
                ("kbprop_a", "STR-4", "approved"),
                ("kbprop_b", "STR-5", "rejected"),
                ("kbprop_c", "STR-6", "approved"),
                ("kbprop_d", "STR-6", "applied"),
            ):
                conn.execute(
                    text(
                        "INSERT INTO kb_proposal (id, kind, target, base_version, changes, "
                        "rationale, status, author, created_at, decided_at, decided_by) VALUES "
                        "(:id, 'rule', :target, 1, '{}', 'made-up', :status, 'client:coach', "
                        ":at, :at, 'user')"
                    ),
                    {"id": ident, "target": target, "status": status, "at": at},
                )
        db.upgrade(engine, "0090")
        with engine.connect() as conn:
            links = {
                (r.rule_id, r.version): r.proposal_id
                for r in conn.execute(
                    text("SELECT rule_id, version, proposal_id FROM kb_rule_revision")
                )
            }
        assert links == {
            ("STR-4", 1): None,
            ("STR-4", 2): "kbprop_a",
            ("STR-5", 2): None,
            ("STR-6", 2): None,
        }
        assert "plan_concept" in inspect(engine).get_table_names()
        cfg = db._alembic_config()  # pyright: ignore[reportPrivateUsage]
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "0087")
        assert "plan_concept" not in inspect(engine).get_table_names()
        names = {c["name"] for c in inspect(engine).get_columns("kb_rule_revision")}
        assert "proposal_id" not in names
    finally:
        engine.dispose()
