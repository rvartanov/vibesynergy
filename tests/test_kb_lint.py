"""The knowledge-base lint (#120): retired names, rule ranges, tool names and fixed thresholds.

Every AI coach gets the warnings in the handbook; the athlete sees them on Coach → Methods &
rules. A warning only: the text changes through a proposal the athlete approves.
"""

from __future__ import annotations

import json
from collections import OrderedDict

import pytest
from fastapi.testclient import TestClient

from vibesynergy.coach_runner.tools import COACH_SCOPES, ToolBox
from vibesynergy.mcp.server import tool_names
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_handbook, coach_prompts, kb_lint, knowledge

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
    assert kb_lint.unknown_rules(text, FAMILIES) == ["TRI-9"]


def test_a_family_out_of_use_or_retired_is_dead_and_one_never_held_is_not() -> None:
    text = "Zie PLAN-1 en PLAN-7, OLD-1..8 en OLD-2; Z2-3 rustig, NEW-4 uit een ander artikel."
    # OLD's rules are all archived here, PLAN is retired everywhere (#331); NEW and Z2 were
    # never rules of this knowledge base, as in a fresh install.
    assert kb_lint.unknown_rules(text, FAMILIES, known={"OLD"}) == [
        "PLAN-1",
        "PLAN-7",
        "OLD-1..8",
        "OLD-2",
    ]
    assert kb_lint.unknown_rules("TRI-1..9", FAMILIES) == []  # rule_ranges' to judge


def test_tool_names_come_from_the_real_registry() -> None:
    known = tool_names()
    assert {"vibesynergy_coach_write", "vibesynergy_thresholds", "vibesynergy_kb_get"} <= known
    text = (
        "Lees vibesynergy_today.horizon, schrijf met vibesynergy_plan_* en "
        "de vibesynergy_race_*-tools. Stuur Sam met SendUserMessage via vibesynergy_send. "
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


def test_lint_reads_every_article_and_rule_in_use(runtime) -> None:
    engine = runtime.engine
    coach_prompts.seed(engine)
    _plan(runtime)
    _loop(runtime, "Regels TRI-1..8 en ICU-1..6 zijn leidend. Lees vibesynergy_thresholds.")
    # The seeds and a correct method are clean; the plan article of before the plan builder
    # only gets the hint to archive it once its content has moved (#331).
    assert [w["check"] for w in knowledge.lint(engine)] == ["legacy_plan"]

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
        ("legacy_plan", "article", "example-plan", ["example-plan"]),
    ]
    ranges = [w for w in found if w["check"] == "rule_range"]
    assert [w["expected"] for w in ranges] == [["ICU-1..6"], ["TRI-1..8"]]
    assert all(w["article"] == w["ref"] for w in found)
    assert "ICU-1..6" in ranges[0]["message"] and "vibesynergy_thresholds" in found[2]["message"]

    # Every AI coach is told, in the handbook's warnings.
    _data, warnings = coach_handbook.handbook(engine, scopes=frozenset(COACH_SCOPES))
    assert [w["message"] for w in found] == [w for w in warnings if "scopes" not in w]


def test_fixed_thresholds_only_in_instructions_method_and_plan(runtime) -> None:
    engine = runtime.engine
    _plan(runtime, "Drempels tot de test: FTP **300 W**.")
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
        slug="example-plan",
        author="user",
        rules=[{"id": "TRI-8", "text": "Fiets Z2 onder LTHR 140.", "grade": "C"}],
    )
    assert _checks(engine, "fixed_threshold") == [
        ("example-plan", ["FTP 300 W"]),
        ("TRI-8", ["LTHR 140"]),
    ]
    rule = next(w for w in knowledge.lint(engine) if w["ref"] == "TRI-8")
    assert rule["kind"] == "rule" and rule["article"] == "example-plan"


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
    assert [w["check"] for w in knowledge.lint(engine)] == ["legacy_plan"]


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
    assert len(propose(kind="rule", target="TRI-3", new_text="Planregel 3, FTP 300 W.")) == 1


def test_methods_and_rules_shows_the_warnings(runtime) -> None:
    _loop(runtime, "Regels ICU-1..4 zijn leidend.")
    client = TestClient(create_portal_app(runtime), base_url="http://localhost")
    data = client.get("/api/knowledge/methods").json()["data"]
    assert [(w["check"], w["article"], w["names"], w["expected"]) for w in data["warnings"]] == [
        ("rule_range", "ai-coach-loop", ["ICU-1..4"], ["ICU-1..6"])
    ]


# --- the kept outcome per text (#1179) -----------------------------------------------------


@pytest.fixture
def checked(monkeypatch) -> list[str]:
    """An empty store of kept outcomes, and the refs of the texts really checked."""
    refs: list[str] = []
    check = knowledge._text_warnings

    def counted(ctx, kind, ref, *args, **scope):
        if ref.startswith("example-"):  # a new database holds an article of its own
            refs.append(ref)
        return check(ctx, kind, ref, *args, **scope)

    monkeypatch.setattr(knowledge, "_text_warnings", counted)
    monkeypatch.setattr(knowledge, "_kept", OrderedDict())
    return refs


def _article(runtime, slug: str, body: str, **fields) -> None:
    fields = {"title": "Example", "topic": "example", **fields}
    knowledge.upsert_article(runtime.engine, slug=slug, author="user", body_md=body, **fields)


def test_an_unchanged_text_is_checked_once_and_an_edited_one_at_once(runtime, checked) -> None:
    engine = runtime.engine
    _article(runtime, "example-a", "Lees vibesynergy_nope.")
    _article(runtime, "example-b", "Rustig.")
    first = knowledge.lint(engine)
    assert _checks(engine, "unknown_tool") == [("example-a", ["vibesynergy_nope"])]
    assert knowledge.lint(engine) == first
    assert sorted(checked) == ["example-a", "example-b"]

    checked.clear()
    _article(runtime, "example-a", "Lees vibesynergy_gone.")
    assert _checks(engine, "unknown_tool") == [("example-a", ["vibesynergy_gone"])]
    assert checked == ["example-a"]


def test_an_edit_of_what_a_text_depends_on_gives_the_new_outcome_at_once(
    runtime, checked, monkeypatch
) -> None:
    engine = runtime.engine
    _article(runtime, "example-a", "Zie `evidence-example`, regels ABC-1..2 en ABC-2. FTP 300 W.")
    rules = [{"id": f"ABC-{n}", "text": f"Regel {n}.", "grade": "C"} for n in (1, 2, 3)]

    assert _checks(engine, "dead_article") == [("example-a", ["evidence-example"])]
    assert _checks(engine, "rule_range") == []
    # The article it names comes, with one rule more than the text says.
    _article(runtime, "evidence-example", "Rustig.", rules=rules)
    assert _checks(engine, "dead_article") == []
    assert _checks(engine, "rule_range") == [("example-a", ["ABC-1..2"])]
    # It is archived, and its rules with it.
    _article(runtime, "evidence-example", "Rustig.", status="archived")
    assert _checks(engine, "dead_article") == [("example-a", ["evidence-example"])]
    assert _checks(engine, "unknown_rule") == [("example-a", ["ABC-1..2", "ABC-2"])]

    # Its own topic decides which checks apply.
    assert _checks(engine, "fixed_threshold") == []
    _article(
        runtime,
        "example-a",
        "Zie `evidence-example`, regels ABC-1..2 en ABC-2. FTP 300 W.",
        topic="coach-prompts",
    )
    assert _checks(engine, "fixed_threshold") == [("example-a", ["FTP 300 W"])]

    # The install's markers and the retired names.
    marked = knowledge.lint(engine, markers=("evidence-example",))
    assert [(w["ref"], w["names"]) for w in marked if w["check"] == "private_marker"] == [
        ("example-a", ["evidence-example"])
    ]
    assert _checks(engine, "private_marker") == []
    monkeypatch.setitem(knowledge.SLUG_ALIASES, "regels", "example-b")
    assert _checks(engine, "retired_name") == [("example-a", ["regels"])]


def test_a_caller_cannot_change_the_kept_outcome(runtime, checked) -> None:
    engine = runtime.engine
    _article(runtime, "example-a", "Regels ABC-1..2.", rules=[{"id": "ABC-1", "text": "Rustig."}])
    first = knowledge.lint(engine)
    expected = json.dumps(first)
    for _ in range(2):  # the outcome of the check itself, then a kept one
        found = knowledge.lint(engine)
        assert json.dumps(found) == expected
        for item in [*first, *found]:
            item["names"].append("x")
            item["expected"].append("x")
            item["message"] = "x"
    assert json.dumps(knowledge.lint(engine)) == expected


def test_the_kept_outcomes_are_bounded(runtime, checked, monkeypatch) -> None:
    monkeypatch.setattr(knowledge, "_KEPT_MAX", 2)
    for name in ("a", "b", "c"):
        _article(runtime, f"example-{name}", "Lees vibesynergy_nope.")
    for _ in range(2):
        assert len(_checks(runtime.engine, "unknown_tool")) == 3
        assert len(knowledge._kept) == 2
