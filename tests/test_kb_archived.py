"""Archived knowledge-base articles are out of use everywhere (#331), and no article is the plan.

An archived article (and its rules and sources) is never in search, the article list of
vibesynergy_kb_get, the handbook, the booklet, the plan export, the lint or a coach context.
It is still read by its slug, with its history, for an audit or to bring it back. The plan's
rules come from the method the athlete chose; an article whose slug ends in ``-plan`` is not
special any more. Every name and rule here is made up.
"""

from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest
from alembic import command
from conftest import drop_workout_method, method_with_rules
from sqlalchemy import text
from test_plan_methods import _method_kb, _workout_kb

from vibesynergy.coach_runner import context, replan
from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.core.config import ConfigError, load_settings
from vibesynergy.query import booklet, coach_handbook, knowledge, plan_export
from vibesynergy.store import db

DAY = date(2026, 11, 10)


def _evidence(runtime) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="evidence-example",
        author="user",
        title="Voorbeeldbewijs",
        body_md="Rustige weken helpen.",
        topic="example",
        rules=[{"id": "EX-1", "text": "Na drie weken een rustige week.", "grade": "B"}],
        sources=[{"id": "ex-source", "citation": "Voorbeeld et al. 2020"}],
    )


def _old_plan(runtime, status: str = "archived") -> None:
    """A race-specific plan article from before the plan builder, then archived."""
    knowledge.upsert_article(
        runtime.engine,
        slug="example-race-plan",
        author="user",
        title="Plan voor de voorbeeldrace",
        body_md="Weekstructuur met zebrapad-intervallen.",
        topic="example-race",
        rules=[{"id": "OLD-1", "text": "Zebrapadregel: twee harde dagen.", "grade": "C"}],
        sources=[{"id": "old-source", "citation": "Zebrapad 1999"}],
    )
    knowledge.edit_article(
        runtime.engine, "example-race-plan", author="user", expected_version=1, status=status
    )


def _call(runtime, name: str, arguments: dict) -> dict:
    box = ToolBox(runtime, frozenset(COACH_SCOPES))
    answer, is_error = box.call(name, arguments)
    assert not is_error, answer
    return json.loads(answer)["data"]


# --- search, kb_get, the handbook ------------------------------------------------------------


def test_an_archived_article_is_out_of_search_list_and_handbook(runtime) -> None:
    engine = runtime.engine
    _evidence(runtime)
    _old_plan(runtime, status="active")
    knowledge.upsert_article(
        engine, slug="example-race-plan", author="user", body_md="Zebrapad, nog in gebruik."
    )
    # In use, it is found; this is what the index held for archived text before #331 too.
    assert {h["ref"] for h in knowledge.search(engine, "zebrapad")} >= {"example-race-plan"}
    knowledge.edit_article(
        engine, "example-race-plan", author="user", expected_version=2, status="archived"
    )

    assert knowledge.search(engine, "zebrapad") == []
    assert knowledge.search(engine, "OLD-1") == []
    refs = {h["ref"] for h in knowledge.search(engine, "rustige")}
    assert {"evidence-example", "EX-1"} <= refs and "example-race-plan" not in refs
    assert "example-race-plan" not in {a["slug"] for a in knowledge.active_articles(engine)}
    listed = _call(runtime, "vibesynergy_kb_get", {})["articles"]
    assert "example-race-plan" not in {a["slug"] for a in listed}
    assert "evidence-example" in {a["slug"] for a in listed}
    hits = _call(runtime, "vibesynergy_kb_search", {"query": "zebrapad"})["hits"]
    assert hits == []

    index = coach_handbook.knowledge_index(engine)
    assert "example-race-plan" not in {a["slug"] for a in index["articles"]}
    assert "OLD-1" not in index["rule_ids"] and "EX-1" in index["rule_ids"]
    assert knowledge.rules_in_use(engine) >= {"EX-1"} and "OLD-1" not in knowledge.rules_in_use(
        engine
    )


def test_an_archived_article_is_still_read_by_slug_with_its_history(runtime) -> None:
    _old_plan(runtime)
    article = _call(runtime, "vibesynergy_kb_get", {"slug": "example-race-plan"})
    assert article["status"] == "archived" and article["in_use"] is False
    assert {v["status"] for v in article["history"]} == {"active", "archived"}
    rule = _call(runtime, "vibesynergy_kb_get", {"rule_id": "OLD-1"})
    assert rule["in_use"] is False and rule["article"]["status"] == "archived"
    # Brought back, it is in use again.
    knowledge.edit_article(
        runtime.engine, "example-race-plan", author="user", expected_version=2, status="active"
    )
    assert knowledge.get_article(runtime.engine, "example-race-plan")["in_use"] is True
    found = {h["ref"] for h in knowledge.search(runtime.engine, "zebrapad")}
    assert {"example-race-plan", "old-source"} <= found


def test_retired_is_still_accepted_and_stored_as_archived(runtime) -> None:
    _old_plan(runtime, status="retired")
    assert knowledge.get_article(runtime.engine, "example-race-plan")["status"] == "archived"
    with pytest.raises(ValueError, match="draft, active or archived"):
        knowledge.edit_article(
            runtime.engine, "example-race-plan", author="user", expected_version=2, status="gone"
        )


def test_the_migration_moves_retired_to_archived_and_empties_the_index(tmp_path) -> None:
    engine = db.create_db_engine(tmp_path / "kb.db")
    try:
        db.upgrade(engine, "0081")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO kb_article (id, slug, topic, title, body_md, evidence_grade, "
                    "status, version, created_at, updated_at, author) VALUES ('a1', 'old-loop', "
                    "'old', 'Oud', 'Tekst.', 'C', 'retired', 1, '2026-01-01 00:00:00', "
                    "'2026-01-01 00:00:00', 'user')"
                )
            )
            conn.execute(text("CREATE VIRTUAL TABLE kb_fts USING fts5(kind, ref, title, body)"))
            conn.execute(text("INSERT INTO kb_fts VALUES ('article', 'old-loop', 'Oud', 'Tekst')"))
        db.upgrade(engine)
        with engine.connect() as conn:
            status = "SELECT status FROM kb_article WHERE slug = 'old-loop'"
            assert conn.execute(text(status)).scalar() == "archived"
            assert conn.execute(text("SELECT count(*) FROM kb_fts")).scalar() == 0
        # Written after the upgrade: a version, a proposal and a KB change that archive.
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO kb_article_revision (article_id, version, slug, topic, title, "
                    "body_md, evidence_grade, status, author, created_at) VALUES ('a1', 2, "
                    "'old-loop', 'old', 'Oud', 'Tekst.', 'C', 'archived', 'user', "
                    "'2026-01-02 00:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO kb_proposal (id, kind, target, base_version, changes, "
                    "rationale, status, author, created_at) VALUES ('p1', 'article', "
                    "'old-loop', 1, :changes, 'Weg.', 'applied', 'user', '2026-01-02 00:00:00')"
                ),
                {"changes": json.dumps({"status": "archived"})},
            )
            diff = [{"field": "status", "type": "value", "before": "active", "after": "archived"}]
            conn.execute(
                text(
                    "INSERT INTO kb_change (proposal_id, kind, target, title, created_at, "
                    "author, reason, grounds, base_version, version, diff, status) VALUES "
                    "('p1', 'article', 'old-loop', 'Oud', '2026-01-02 00:00:00', 'user', "
                    "'Weg.', '{}', 1, 2, :diff, 'applied')"
                ),
                {"diff": json.dumps(diff)},
            )
        # Down again: archived is retired as before, everywhere it was written.
        cfg = db._alembic_config()
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "0081")
        with engine.connect() as conn:
            assert conn.execute(text(status)).scalar() == "retired"
            assert conn.execute(
                text("SELECT status FROM kb_article_revision WHERE article_id = 'a1'")
            ).scalar() == ("retired")
            changes = conn.execute(text("SELECT changes FROM kb_proposal")).scalar()
            assert json.loads(changes)["status"] == "retired"
            stored = json.loads(conn.execute(text("SELECT diff FROM kb_change")).scalar())
            assert stored[0]["after"] == "retired" and stored[0]["before"] == "active"
    finally:
        engine.dispose()


# --- the booklet and the export: the method's rules, and an old plan article until archived --


def test_booklet_and_export_print_the_methods_rules_in_use_only(runtime) -> None:
    engine = runtime.engine
    _evidence(runtime)
    _old_plan(runtime)
    # The method cites a rule in use, a rule of the archived article and one that is not there.
    method_with_rules(engine, ["EX-1", "OLD-1", "GONE-1"])
    knowledge.upsert_article(
        engine,
        slug="another-race-plan",
        author="user",
        title="Nog een racespecifiek plan",
        body_md="Tekst.",
        topic="another-race",
        rules=[{"id": "RACE-1", "text": "Racespecifiek.", "grade": "C"}],
    )
    info = booklet.data(engine, DAY)
    assert info["method"]["id"] == "friel"
    # The method's rule in use, then the active old plan article's until it is archived.
    assert [(r["id"], r["source"]) for r in info["rules"]] == [
        ("EX-1", "method"),
        ("RACE-1", "legacy_plan"),
    ]
    page = booklet.render(info, "en")
    assert "Rules of your method: Voorbeeldmethode" in page and "EX-1" in page
    assert "OLD-1" not in page and "RACE-1" in page
    sections = {s["key"]: s for s in plan_export.extras(engine, DAY)}
    assert [row[0] for row in sections["rules"]["rows"]] == ["EX-1", "RACE-1"]
    # Archived, the old plan article is read nowhere.
    knowledge.edit_article(
        engine, "another-race-plan", author="user", expected_version=1, status="archived"
    )
    assert [r["id"] for r in booklet.data(engine, DAY)["rules"]] == ["EX-1"]


def test_without_a_method_article_an_active_old_plan_article_still_counts(runtime) -> None:
    engine = runtime.engine
    _old_plan(runtime, status="active")
    info = booklet.data(engine, DAY)
    assert info["method"] is None
    assert [(r["id"], r["source"]) for r in info["rules"]] == [("OLD-1", "legacy_plan")]
    assert "Regels van het schema" in booklet.render(info, "nl")
    assert [
        r[0] for r in {s["key"]: s for s in plan_export.extras(engine, DAY)}["rules"]["rows"]
    ] == ["OLD-1"]
    # It is in Coach → Methods & rules, the coach state, and the lint asks to archive it.
    groups = knowledge.methods_index(engine)["groups"]
    assert "example-race-plan" in {a["slug"] for a in groups["method"]}
    legacy = _call(runtime, "vibesynergy_coach_state", {})["legacy_plan"]
    assert legacy["articles"] == ["example-race-plan"] and legacy["rules"][0]["id"] == "OLD-1"
    hints = [w for w in knowledge.lint(engine) if w["check"] == "legacy_plan"]
    assert [w["ref"] for w in hints] == ["example-race-plan"]


def test_without_a_method_or_a_plan_article_the_booklet_has_no_rules(runtime) -> None:
    info = booklet.data(runtime.engine, DAY)
    assert info["method"] is None and info["rules"] == []
    assert "Regels van" not in booklet.render(info, "nl")
    assert "rules" not in {s["key"] for s in plan_export.extras(runtime.engine, DAY)}
    assert _call(runtime, "vibesynergy_coach_state", {})["legacy_plan"] is None


# --- the coach contexts ----------------------------------------------------------------------


def test_an_archived_articles_rules_never_reach_a_runner_context(runtime) -> None:
    engine = runtime.engine
    _workout_kb(runtime)
    _method_kb(runtime, "friel")  # the seed in docs/plan-methods; its adjust rules cite KB rules
    knowledge.upsert_article(
        engine,
        slug="evidence-example",
        author="user",
        title="In gebruik",
        body_md="Tekst.",
        topic="example",
        rules=[{"id": r, "text": "Regel in gebruik.", "grade": "B"} for r in ("TID-4", "HRV-2")],
    )
    knowledge.upsert_article(
        engine,
        slug="example-race-plan",
        author="user",
        title="Gearchiveerd",
        body_md="Tekst.",
        topic="example-race",
        rules=[{"id": r, "text": "Regel buiten gebruik.", "grade": "C"} for r in ("SLEEP-2",)],
    )
    knowledge.edit_article(
        engine, "example-race-plan", author="user", expected_version=1, status="archived"
    )

    method = replan._method(runtime)  # the replan run's context block
    cited = {k for r in method["adjust"]["rules"] for k in r.get("kb") or []}
    assert "TID-4" in cited and "SLEEP-2" not in cited
    state = _call(runtime, "vibesynergy_coach_state", {})
    assert state["method"]["article"] == "method-friel"
    assert "SLEEP-2" not in json.dumps(state)
    due = context._kb_due(runtime, DAY, {})
    assert "example-race-plan" not in {a["slug"] for a in due["check"]}


def test_the_coach_state_note_names_no_plan_article(runtime) -> None:
    note = _call(runtime, "vibesynergy_coach_state", {})["note"]
    assert "plan article" not in note and "plan model" in note


# --- the lint ----------------------------------------------------------------------------------


def test_lint_names_dead_rule_and_article_references(runtime) -> None:
    engine = runtime.engine
    drop_workout_method(runtime)
    _evidence(runtime)
    _old_plan(runtime)
    knowledge.upsert_article(
        engine,
        slug="ai-coach-loop",
        author="user",
        title="Werkwijze",
        topic="coach-loop",
        body_md=(
            "Lees example-race-plan en `evidence-missing`; regels OLD-1..1, PLAN-7 en EX-1. "
            "Zie ook `evidence-example`."
        ),
    )
    found = {(w["check"], w["ref"]): w["names"] for w in knowledge.lint(engine)}
    # The family of the archived article's rules has no rule in use any more.
    assert found[("unknown_rule", "ai-coach-loop")] == ["OLD-1..1", "PLAN-7"]
    assert found[("dead_article", "ai-coach-loop")] == ["example-race-plan", "evidence-missing"]
    assert len(found) == 2


def test_lint_names_personal_markers_in_product_articles(runtime, env) -> None:
    engine = runtime.engine
    drop_workout_method(runtime)
    knowledge.upsert_article(
        engine,
        slug="evidence-example",
        author="user",
        title="Voorbeeld",
        topic="example",
        body_md="Voor de Hometown Run: rustig.",
        rules=[{"id": "EX-1", "text": "In Hometown traint de Run group op zondag.", "grade": "C"}],
    )
    assert knowledge.lint(engine) == []  # no list, no check
    markers = ("Hometown", "Run group")
    found = [(w["ref"], w["names"]) for w in knowledge.lint(engine, markers=markers)]
    assert found == [("evidence-example", ["Hometown"]), ("EX-1", ["Hometown", "Run group"])]

    # The list comes from the install's own config, never from the repository.
    env.write_text(env.read_text() + '\n[knowledge]\nprivate_markers = ["Hometown", " ", 7]\n')
    with pytest.raises(ConfigError, match="private_markers"):
        load_settings()
    env.write_text(env.read_text().replace(', " ", 7]', ', "x", "Run group"]'))
    assert knowledge.private_markers(load_settings()) == ("Hometown", "Run group")
    assert knowledge.private_markers(SimpleNamespace(knowledge={})) == ()


def test_a_method_that_cannot_be_read_is_a_warning_not_a_silent_null(runtime, monkeypatch) -> None:
    from vibesynergy.query import plan_rules

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(plan_rules, "chosen", broken)
    box = ToolBox(runtime, frozenset(COACH_SCOPES))
    answer, is_error = box.call("vibesynergy_coach_state", {})
    assert not is_error
    reply = json.loads(answer)
    assert reply["data"]["method"] is None
    assert any("method could not be read (RuntimeError)" in w for w in reply["meta"]["warnings"])


def test_a_fresh_install_with_the_seeds_has_no_dead_rule_references(runtime) -> None:
    """Product seed text names rule families a fresh install does not hold yet: no warning."""
    from vibesynergy.query import coach_prompts

    coach_prompts.seed(runtime.engine)  # the workout method came with the migrations
    _method_kb(runtime)  # every method seed in docs/plan-methods
    found = [w for w in knowledge.lint(runtime.engine) if w["check"] == "unknown_rule"]
    assert found == []
