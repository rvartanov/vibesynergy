"""#290 phase C: the KB-write gate of the plan builder.

A change to ``method-*``, ``season-method`` or ``workout-method`` that would take effect
without the athlete approving it (``vibesynergy_kb_upsert``, a grounded or editorial
proposal) first runs the audit's fast cases of the affected method with the new text, and is
refused when it brings new invariant failures. The KB is the seed KB of
``test_plan_audit.py``; every athlete and text change is made up. To keep the suite fast the
real-matrix tests run a few cases of one method; the wiring tests force the gate's verdict
with a zero time limit."""

from __future__ import annotations

import json

import anyio
import pytest
from mcp import Client
from test_plan_audit import SYNTHETIC

from vibesynergy.mcp import roles
from vibesynergy.mcp.server import build_server
from vibesynergy.query import kb_seeds, knowledge, plan_audit, plan_gate

SLUG = "method-reverse"


def _reverse() -> dict:
    return next(a for a in plan_audit.repo_articles() if a["slug"] == SLUG)


BODY = _reverse()["body_md"].strip()  # the KB keeps the text without its last newline
# Made-up edits of the reverse method's values.
BROKEN = BODY.replace("recovery_share = 0.65", "recovery_share = 1.6")
COMMENT = BODY.replace("min_weeks = 10", "min_weeks = 10  # a made-up comment")
NO_NAME = BODY.replace(
    'name = { nl = "Omgekeerde periodisering", en = "Reverse periodisation" }\n', ""
)
PROSE = BODY.replace("**Kernprincipes", "**Kernprincipes (made-up note)", 1)


@pytest.fixture(scope="module")
def kb(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("gate"), missing=SYNTHETIC) as rt:
        yield rt


@pytest.fixture
def few_cases(monkeypatch):
    """Three fast cases of the method, not all of them, so a check takes seconds."""
    whole = plan_gate._cases  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(plan_gate, "_cases", lambda defs, slug: whole(defs, slug)[:3])
    plan_gate._BASELINES.clear()  # pyright: ignore[reportPrivateUsage]


def test_the_edits_change_what_they_should() -> None:
    assert BROKEN != BODY and COMMENT != BODY and NO_NAME != BODY and PROSE != BODY
    assert plan_gate.builder_values(PROSE) == plan_gate.builder_values(BODY)


def test_only_the_articles_the_builder_reads_are_gated() -> None:
    for slug in ("method-reverse", "method-new_one", "season-method", "workout-method"):
        assert plan_gate.gated(slug)
    for slug in ("evidence-recovery", "plan-builder-help", "form-zones", "", None):
        assert not plan_gate.gated(slug)


def test_other_articles_and_no_text_change_run_nothing(kb) -> None:
    verdict = plan_gate.check_article(kb.engine, "evidence-recovery", "# Made up")
    assert verdict.ok and verdict.reason == "not_gated" and not verdict.checked
    assert plan_gate.check_article(kb.engine, SLUG, None).reason == "not_gated"


def test_a_text_change_outside_the_values_runs_nothing(kb) -> None:
    verdict = plan_gate.check_article(kb.engine, SLUG, PROSE)
    assert verdict.ok and verdict.reason == "no_builder_values" and not verdict.checked


def test_a_method_that_no_longer_reads_is_refused_before_any_case(kb) -> None:
    verdict = plan_gate.check_article(kb.engine, SLUG, NO_NAME)
    assert not verdict.ok and verdict.problems == ["method.name"] and not verdict.checked
    assert "method.name" in verdict.message() and "not applied" in verdict.message()


def test_a_change_that_breaks_plans_is_refused_with_the_list(kb, few_cases, tmp_path) -> None:
    verdict = plan_gate.check_article(kb.engine, SLUG, BROKEN, where=tmp_path)
    assert verdict.checked and verdict.methods == ["reverse"] and verdict.cases == 3
    assert not verdict.ok and verdict.new, verdict.as_dict()
    first = verdict.new[0]
    assert first["method"] == "reverse" and first["after"] > first["before"]
    assert f"reverse: {first['invariant']} fails in" in verdict.message()
    with pytest.raises(plan_gate.Refused) as refused:
        plan_gate.refuse_if_worse(kb.engine, SLUG, BROKEN, where=tmp_path)
    assert refused.value.verdict.new == verdict.new
    # The KB itself is untouched: the check ran in scratch databases.
    current = {a["slug"]: a["body_md"] for a in plan_audit.current_articles(kb.engine)}
    assert current[SLUG] == BODY


def test_a_harmless_value_change_passes(kb, few_cases, tmp_path) -> None:
    verdict = plan_gate.check_article(kb.engine, SLUG, COMMENT, where=tmp_path)
    assert verdict.checked and verdict.ok, verdict.as_dict()
    assert "no new failures" in verdict.message()


def test_a_shared_article_runs_one_case_per_method(kb) -> None:
    defs = plan_gate._defs(plan_audit.current_articles(kb.engine))  # pyright: ignore[reportPrivateUsage]
    cases = plan_gate._cases(defs, "season-method")  # pyright: ignore[reportPrivateUsage]
    assert sorted(c.method for c in cases) == plan_audit.season_methods(defs)
    mine = plan_gate._cases(defs, SLUG)  # pyright: ignore[reportPrivateUsage]
    assert mine and {c.method for c in mine} == {"reverse"}


def test_a_check_that_runs_out_of_time_refuses(kb, tmp_path) -> None:
    verdict = plan_gate.check_article(kb.engine, SLUG, COMMENT, timeout=0, where=tmp_path)
    assert verdict.timed_out and not verdict.ok
    assert "did not finish within 0 s" in verdict.message()


# --- where it is wired: the upsert tool and the proposals -------------------------------------


@pytest.fixture
def install(runtime, monkeypatch):
    """An install with the reverse method as the athlete's own article (a shipped one is
    read-only, see test_kb_notes); every gate check runs out of time at once."""
    seeds = [s for s in kb_seeds.load() if s.slug != SLUG]
    monkeypatch.setattr(kb_seeds, "load", lambda *a, **k: seeds)
    monkeypatch.setattr(kb_seeds, "product_slugs", lambda: frozenset(s.slug for s in seeds))
    knowledge.upsert_article(
        runtime.engine,
        slug=SLUG,
        title="Omgekeerde periodisering",
        topic="plan-methods",
        body_md=BODY,
        author="athlete",
    )
    # The sport methods reverse names (#801): without them it plans no whole triathlon and the
    # gate has no case to run.
    for other in plan_audit.repo_articles():
        if other["slug"] in ("method-pyramidal", "method-coggan", "method-css"):
            knowledge.upsert_article(
                runtime.engine,
                slug=other["slug"],
                title=other["slug"],
                topic="plan-methods",
                body_md=other["body_md"],
                author="athlete",
            )
    roles.set_role(runtime.engine, "own-agent", roles.OWN)
    monkeypatch.setattr(plan_gate, "TIMEOUT", 0.0)
    return runtime


def _call(rt, tool: str, **args) -> dict:
    async def go():
        async with Client(build_server(rt)) as client:
            return await client.call_tool(tool, args)

    result = anyio.run(go)
    text = result.content[0].text if result.content else ""
    if result.is_error:
        raise ValueError(text)
    return result.structured_content or json.loads(text)


def test_kb_upsert_refuses_a_method_change_the_gate_does_not_pass(install) -> None:
    with pytest.raises(ValueError, match="not applied, because it would break plans"):
        _call(install, "vibesynergy_kb_upsert", slug=SLUG, body_md=COMMENT)
    assert knowledge.get_article(install.engine, SLUG)["body_md"] == BODY
    # Text the builder does not read, and other articles, are written as before.
    _call(install, "vibesynergy_kb_upsert", slug=SLUG, body_md=PROSE)
    assert knowledge.get_article(install.engine, SLUG)["body_md"] == PROSE
    _call(
        install,
        "vibesynergy_kb_upsert",
        slug="evidence-made-up",
        title="Made up",
        topic="test",
        body_md="# Made up",
    )


def test_kb_upsert_checks_a_revert_too(install) -> None:
    _call(install, "vibesynergy_kb_upsert", slug=SLUG, body_md=PROSE)
    assert knowledge.candidate_body(install.engine, SLUG, None, revert_to=1) == BODY
    assert knowledge.candidate_body(install.engine, SLUG, None, revert_to=9) is None
    assert knowledge.candidate_body(install.engine, "method-none", None, revert_to=1) is None
    assert knowledge.candidate_body(install.engine, SLUG, COMMENT) == COMMENT


def test_a_grounded_proposal_the_gate_does_not_pass_waits(install) -> None:
    proposal = knowledge.propose_change(
        install.engine,
        kind="article",
        target=SLUG,
        rationale="Made-up change of the reverse method.",
        author="client:own-agent",
        changes={"body_md": COMMENT},
        requested_by_athlete=True,
        request_ref="'Made-up request.'",
    )
    assert proposal["status"] == "pending"
    assert proposal["grounds"]["applied"] is False
    assert proposal["grounds"]["reason"] == "plan_audit"
    gate = proposal["editorial"]["plan_audit"]
    assert gate["ok"] is False and gate["timed_out"] and gate["slug"] == SLUG
    assert knowledge.get_article(install.engine, SLUG)["body_md"] == BODY
    assert "plan_audit" in knowledge.GROUNDS_REASONS and "plan_audit" in (
        knowledge.EDITORIAL_REASONS
    )


def test_a_proposal_outside_the_values_keeps_its_old_path(install) -> None:
    proposal = knowledge.propose_change(
        install.engine,
        kind="article",
        target=SLUG,
        rationale="Made-up wording.",
        author="client:own-agent",
        changes={"body_md": PROSE},
        requested_by_athlete=True,
        request_ref="'Made-up request.'",
    )
    assert proposal["status"] == "applied", (proposal["grounds"], proposal["editorial"])
    assert proposal["editorial"]["plan_audit"]["reason"] == "no_builder_values"


class _Failure:
    def __init__(self, invariant: str, severity: str, seen: str = "") -> None:
        self.invariant, self.severity, self.seen = invariant, severity, seen


class _Case:
    method = "reverse"


class _Outcome:
    case = _Case()

    def __init__(self, *failures: _Failure) -> None:
        self.failures = list(failures)


@pytest.mark.parametrize(
    ("failures", "expected"),
    [
        ([("week.hours", "warning"), ("week.hours", "error")], 1),
        ([("week.hours", "error"), ("week.hours", "warning")], 1),
        ([("week.hours", "error"), ("week.hours", "error")], 1),
        ([("week.hours", "warning"), ("week.hours", "warning")], 0),
    ],
)
def test_a_case_counts_once_when_it_has_an_error(monkeypatch, failures, expected) -> None:
    """An error after a warning counts; two errors of one invariant count once."""
    outcome = _Outcome(*(_Failure(i, s) for i, s in failures))
    _count(monkeypatch, [outcome])
    got, _, _ = _count(monkeypatch, [outcome])
    assert got.get(("reverse", "week.hours"), 0) == expected


def test_two_cases_with_the_same_error_count_as_two(monkeypatch) -> None:
    got, totals, seen = _count(
        monkeypatch,
        [
            _Outcome(_Failure("week.hours", "warning"), _Failure("week.hours", "error", "74/405")),
            _Outcome(_Failure("week.hours", "error")),
        ],
    )
    assert got == {("reverse", "week.hours"): 2} and totals == {"reverse": 2}
    assert seen[("reverse", "week.hours")] == "74/405"


def test_an_error_of_another_invariant_after_a_warning_counts(monkeypatch) -> None:
    got, _, _ = _count(
        monkeypatch,
        [_Outcome(_Failure("season.recovery", "warning"), _Failure("week.hours", "error"))],
    )
    assert got == {("reverse", "week.hours"): 1}


def _count(monkeypatch, outcomes):
    import contextlib

    monkeypatch.setattr(plan_audit, "scratch", lambda *_a, **_k: contextlib.nullcontext())
    monkeypatch.setattr(plan_audit, "run", lambda *_a, **_k: outcomes)
    return plan_gate._counts([], [], 1e18, None)  # pyright: ignore[reportPrivateUsage]
