"""The knowledge-base lint (#120): retired names, rule ranges, tool names and fixed thresholds.

Every AI coach gets the warnings in the handbook; the athlete sees them on Coach → Methods &
rules. A warning only: the text changes through a proposal the athlete approves.
"""

from __future__ import annotations

import json

import pytest
from conftest import drop_workout_method
from fastapi.testclient import TestClient

from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.mcp.server import tool_names
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_handbook, coach_prompts, kb_lint, knowledge


@pytest.fixture(autouse=True)
def _no_seeded_workout_method(runtime) -> None:
    """Without the workout method every new database gets: its seed cites rules these
    knowledge bases do not hold, which the lint rightly names (#331)."""
    drop_workout_method(runtime)


FAMILIES = {"TRI": set(range(1, 9)), "ICU": set(range(1, 7)), "HRV": set(range(1, 6))}


def _plan(runtime, body: str = "Weekstructuur: ma zwemmen.", rules=None) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="example-plan",
        author="user",
        title="Plan",
        body_md=body,
        topic="example",
        rules=rules
        or [{"id": f"TRI-{n}", "text": f"Planregel {n}.", "grade": "C"} for n in range(1, 9)],
    )


def _loop(runtime, body: str) -> None:
    knowledge.upsert_article(
        runtime.engine,
        slug="ai-coach-loop",
        author="user",
        title="Werkwijze AI-coach",
        body_md=body,
        topic="coach-loop",
        rules=[{"id": f"ICU-{n}", "text": f"Werkregel {n}.", "grade": "C"} for n in range(1, 7)],
    )


def _checks(engine, check: str) -> list[tuple[str, list[str]]]:
    return [(w["ref"], w["names"]) for w in knowledge.lint(engine) if w["check"] == check]


# --- the text checks -------------------------------------------------------------------------


def test_retired_names_are_found_once_in_order() -> None:
    retired = kb_lint.retired_list(knowledge.SLUG_ALIASES)
    text = "Terug naar intervals: `vitality plan source intervals`. Lees claude-coach-loop."
    assert [name for name, _ in kb_lint.retired_names(text, retired)] == [
        "Vitality",
        "plan source",
        "claude-coach-loop",
    ]
    # The plan-source command under the current app name is gone too; the words alone are not.
    assert [n for n, _ in kb_lint.retired_names("vibesynergy plan source", retired)] == [
        "plan source"
    ]
    clean = "VibeSynergy is the only plan source. Lees ai-coach-loop. Vitaliteit telt."
    assert kb_lint.retired_names(clean, retired) == []


def test_a_range_from_one_must_end_at_the_last_rule_in_use() -> None:
    text = "TRI-1..8 en ICU-1..4 zijn leidend, niet alleen TRI-1..5; HRV-1 t/m 5; ICU-1\u20136."
    assert kb_lint.rule_ranges(text, FAMILIES) == [
        ("ICU-1..4", "ICU-1..6"),
        ("TRI-1..5", "TRI-1..8"),
    ]
    # A part of a family is fine while every rule in it exists.
    assert kb_lint.rule_ranges("HRV-4..5 en ICU-2..3", FAMILIES) == []
    assert kb_lint.rule_ranges("HRV-4..7", FAMILIES) == [("HRV-4..7", "HRV-1..5")]
    # A family with no rules in use (or a word like ISO-8601) is no rule reference.
    assert kb_lint.rule_ranges("ABC-1..3, ISO-1..2", FAMILIES) == []


def test_a_single_rule_that_is_not_in_use_is_found() -> None:
    text = "Volg TRI-9 en ICU-2 v3, HRV-* en TRI-9 nog eens; ABC-4 bestaat niet als familie."
    # A family with no rule in use at all is a dead reference too (#331).
    assert kb_lint.unknown_rules(text, FAMILIES) == ["TRI-9", "ABC-4"]


def test_a_family_without_rules_in_use_is_dead_but_zones_and_standards_are_not() -> None:
    text = "Zie PLAN-1 en PLAN-7, OLD-1..8; Z2-3 rustig, ISO-639 en UTF-8, COVID-19."
    assert kb_lint.unknown_rules(text, FAMILIES) == ["PLAN-1", "PLAN-7", "OLD-1..8"]
    # A range of a family in use is rule_ranges' to judge, not this check.
    assert kb_lint.unknown_rules("TRI-1..9", FAMILIES) == []


def test_tool_names_come_from_the_real_registry() -> None:
    known = tool_names()
    assert {"vibesynergy_coach_write", "vibesynergy_thresholds", "vibesynergy_kb_get"} <= known
    text = (
        "Lees vibesynergy_today.horizon, schrijf met vibesynergy_plan_* en "
        "de vibesynergy_icu_*-tools. Stuur Sam met SendUserMessage via vibesynergy_send. "
        "Gebruik ToolSearch."
    )
    assert kb_lint.unknown_tools(text, known) == [
        "SendUserMessage",
        "vibesynergy_send",
        "ToolSearch",
    ]
    assert kb_lint.unknown_tools("vibesynergy_nothing_*", known) == ["vibesynergy_nothing_*"]


def test_fixed_thresholds_with_units_are_found_and_relative_targets_are_not() -> None:
    text = (
        "Tot de test geldt FTP 300 W (sinds 1-3), fiets LTHR 140, drempeltempo lopen "
        "5:00/km, CSS 2:00/100 m; fiets Z2 ook op HR (Friel Z2 120\u2013130). Zwift 200 W."
    )
    assert kb_lint.fixed_thresholds(text) == [
        "FTP 300 W",
        "LTHR 140",
        "5:00/km",
        "2:00/100 m",
        "Z2 120\u2013130",
        "200 W",
    ]
    relative = (
        "Fiets in %FTP (75-85%, 88-94% sweet spot), loop in %LTHR of HR-zone. FTP 20' test "
        "in wk 27, CSS-test in wk 3. Lees de drempels live met vibesynergy_thresholds. "
        "Deadlift max 60 kg; lange rit 180 km; CSS + 2-5 s/100."
    )
    assert kb_lint.fixed_thresholds(relative) == []


# --- the lint on the knowledge base --------------------------------------------------------


def _cited_by_the_seeds(runtime) -> None:
    """The rules the seed prompts name, so a knowledge base with them is clean."""
    knowledge.upsert_article(
        runtime.engine,
        slug="evidence-example",
        author="user",
        title="Voorbeeld",
        body_md="Bewijs.",
        topic="example-evidence",
        rules=[
            *({"id": f"INS-{n}", "text": f"Regel {n}.", "grade": "C"} for n in (1, 2, 3)),
            {"id": "COACH-5", "text": "Werkregel.", "grade": "C"},
            {"id": "HRV-4", "text": "Regel.", "grade": "C"},
            {"id": "TID-4", "text": "Regel.", "grade": "C"},
        ],
    )


def test_lint_reads_every_article_and_rule_in_use(runtime) -> None:
    engine = runtime.engine
    coach_prompts.seed(engine)
    _cited_by_the_seeds(runtime)
    _plan(runtime)
    _loop(runtime, "Regels TRI-1..8 en ICU-1..6 zijn leidend. Lees vibesynergy_thresholds.")
    assert knowledge.lint(engine) == []  # the seeds and a correct method are clean

    _loop(
        runtime,
        "Regels TRI-1..8 en ICU-1..4 zijn leidend. Terug: `vitality plan source intervals`. "
        "Tot de test: FTP 300 W, loop LTHR 170, drempeltempo 5:00/km.",
    )
    knowledge.upsert_article(
        engine,
        slug="coach-prompt-weekly",
        author="user",
        body_md="Lees example (regels TRI-1..5). Stuur Sam met SendUserMessage.",
    )
    found = knowledge.lint(engine)
    assert [(w["check"], w["kind"], w["ref"], w["names"]) for w in found] == [
        ("retired_name", "article", "ai-coach-loop", ["Vitality", "plan source"]),
        ("rule_range", "article", "ai-coach-loop", ["ICU-1..4"]),
        ("fixed_threshold", "article", "ai-coach-loop", ["FTP 300 W", "LTHR 170", "5:00/km"]),
        ("rule_range", "article", "coach-prompt-weekly", ["TRI-1..5"]),
        ("unknown_tool", "article", "coach-prompt-weekly", ["SendUserMessage"]),
    ]
    ranges = [w for w in found if w["check"] == "rule_range"]
    assert [w["expected"] for w in ranges] == [["ICU-1..6"], ["TRI-1..8"]]
    assert all(w["article"] == w["ref"] for w in found)
    assert "ICU-1..6" in ranges[0]["message"] and "vibesynergy_thresholds" in found[2]["message"]

    # Every AI coach is told, in the handbook's warnings.
    _data, warnings = coach_handbook.handbook(engine, scopes=frozenset(COACH_SCOPES))
    assert [w["message"] for w in found] == [w for w in warnings if "scopes" not in w]


def test_fixed_thresholds_only_in_instructions_and_the_working_method(runtime) -> None:
    engine = runtime.engine
    _loop(runtime, "Drempels tot de test: FTP **300 W**.")
    knowledge.upsert_article(
        engine,
        slug="evidence-pacing",
        author="user",
        title="Pacing",
        body_md="Een atleet met FTP 300 W reed 250 W.",  # research may quote numbers
        topic="pacing",
        rules=[{"id": "PACE-1", "text": "Rijd op 250 W.", "grade": "B"}],
    )
    knowledge.upsert_article(
        engine,
        slug="ai-coach-loop",
        author="user",
        rules=[{"id": "ICU-6", "text": "Fiets Z2 onder LTHR 140.", "grade": "C"}],
    )
    # An article whose slug ends in -plan is no longer the plan (#331): no special scope.
    _plan(runtime, "Drempels tot de test: FTP 280 W.")
    assert _checks(engine, "fixed_threshold") == [
        ("ai-coach-loop", ["FTP 300 W"]),
        ("ICU-6", ["LTHR 140"]),
    ]
    rule = next(w for w in knowledge.lint(engine) if w["ref"] == "ICU-6")
    assert rule["kind"] == "rule" and rule["article"] == "ai-coach-loop"


def test_rules_of_an_archived_article_and_inactive_rules_are_left_out(runtime) -> None:
    engine = runtime.engine
    _plan(runtime)
    knowledge.upsert_article(
        engine,
        slug="old-loop",
        author="user",
        title="Oud",
        body_md="Vitality.",
        topic="coach-loop",
        status="retired",
        rules=[{"id": "OLD-1", "text": "Gebruik SendUserMessage.", "grade": "C"}],
    )
    knowledge.upsert_article(
        engine,
        slug="example-plan",
        author="user",
        rules=[{"id": "TRI-7", "text": "Zie TRI-12.", "grade": "C", "active": False}],
    )
    assert knowledge.lint(engine) == []


def test_unknown_rules_and_tools_in_a_rule(runtime) -> None:
    engine = runtime.engine
    _plan(
        runtime,
        rules=[
            *({"id": f"TRI-{n}", "text": f"Planregel {n}.", "grade": "C"} for n in range(1, 8)),
            {"id": "TRI-8", "text": "Zie TRI-9; schrijf met vibesynergy_plan_write.", "grade": "C"},
        ],
    )
    assert _checks(engine, "unknown_rule") == [("TRI-8", ["TRI-9"])]
    assert _checks(engine, "unknown_tool") == [("TRI-8", ["vibesynergy_plan_write"])]


def test_a_proposal_gets_the_new_warnings_before_it_is_approved(runtime) -> None:
    coach_prompts.seed(runtime.engine)
    _plan(runtime)
    _loop(runtime, "Werkwijze.")
    box = ToolBox(runtime, frozenset(COACH_SCOPES) | {"plan.propose"})

    def propose(**arguments) -> list[str]:
        answer, is_error = box.call(
            "vibesynergy_kb_propose_change", {"rationale": "test", **arguments}
        )
        assert not is_error, answer
        return json.loads(answer)["meta"]["warnings"]

    stale = propose(
        kind="article",
        target="ai-coach-loop",
        body_md="ICU-1..4 leidend; FTP 300 W; vitality plan source intervals.",
    )
    assert len(stale) == 3
    assert propose(kind="article", target="ai-coach-loop", body_md="ICU-1..6 leidend.") == []
    weekly = propose(
        kind="article", target="coach-prompt-weekly", body_md="Stuur met SendUserMessage."
    )
    assert len(weekly) == 1 and "SendUserMessage" in weekly[0]
    assert len(propose(kind="rule", target="ICU-3", new_text="Werkregel 3, FTP 300 W.")) == 1


def test_methods_and_rules_shows_the_warnings(runtime) -> None:
    _loop(runtime, "Regels ICU-1..4 zijn leidend.")
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    data = client.get("/api/knowledge/methods").json()["data"]
    assert [(w["check"], w["article"], w["names"], w["expected"]) for w in data["warnings"]] == [
        ("rule_range", "ai-coach-loop", ["ICU-1..4"], ["ICU-1..6"])
    ]
