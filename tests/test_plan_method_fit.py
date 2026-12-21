"""#801: a method plans a goal only when a method fills every sport the goal has.

A swim method is no triathlon method; a sport method that has no roles for a sport cannot
fill it; an id the knowledge base does not have builds nothing. The builder, its preview
(``choice_problems``), the audit's matrix and the form's option list give one answer. All
data is synthetic (the seed knowledge base, a scratch database)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from test_plan_audit import DEFS, SYNTHETIC

from vibesynergy.query import plan_audit, plan_builder, plan_methods

SINGLE_SPORT = ("css", "daniels", "lydiard", "hansons", "pfitzinger")


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("fit"), missing=SYNTHETIC) as rt:
        yield rt


def _build(audit: Any, method: str = "friel", **extra: Any) -> tuple[Any, str | None]:
    """(season, refusal) of a full-distance triathlon on ``method``, as the builder draws it."""
    case = next(
        c for c in plan_audit.base_cases(DEFS) if c.method == "friel" and c.distance == "full"
    )
    settings = {**case.settings(), "method": method, **extra}
    with (
        plan_audit.with_races(audit.engine, case),
        plan_builder.pending(plan_builder.validate(settings)),
    ):
        try:
            return plan_builder.draft(audit.engine, audit.settings.data_dir, plan_audit.TODAY), None
        except plan_builder.InputError as exc:
            return None, str(exc)


def _sports(season: dict[str, Any]) -> Counter[str]:
    return Counter(s["sport"] for w in season["weeks"] for s in w["sessions"])


@pytest.mark.parametrize("method", SINGLE_SPORT)
def test_a_method_for_one_sport_plans_no_triathlon(audit, method: str) -> None:
    season, refused = _build(audit, method)
    assert season is None
    assert refused and "cannot plan this whole goal" in refused


def test_a_method_for_every_sport_still_builds_a_triathlon(audit) -> None:
    season, refused = _build(audit, "friel")
    assert refused is None and season is not None
    assert {"swim", "ride", "run"} <= set(_sports(season))


@pytest.mark.parametrize(
    "mix", [{"swim": "daniels"}, {"run": "coggan"}, {"ride": "css"}, {"run": "abcxyz"}]
)
def test_a_sport_method_without_roles_for_its_sport_is_refused(audit, mix: dict[str, str]) -> None:
    season, refused = _build(audit, sport_methods=mix)
    assert season is None
    assert refused and "cannot fill" in refused


def test_a_sport_method_that_fills_its_sport_is_taken(audit) -> None:
    season, refused = _build(audit, sport_methods={"run": "pyramidal"})
    assert refused is None and season is not None
    assert {"swim", "ride", "run"} <= set(_sports(season))


def test_an_unknown_method_id_builds_nothing(audit) -> None:
    season, refused = _build(audit, "abcxyz")
    assert season is None
    assert refused and "not in the knowledge base" in refused


def test_the_preview_and_the_builder_give_one_answer(audit) -> None:
    """``choice_problems`` (preview, save, MCP) names the same methods the draft refuses."""
    defs = plan_methods.definitions(audit.engine)
    for method in ("friel", *SINGLE_SPORT, "abcxyz"):
        chosen = {"sport": "triathlon", "distance": "full", "method": method, "goal": {}}
        problems = plan_builder.choice_problems(audit.engine, chosen, [], defs)
        refused = _build(audit, method)[1]
        assert bool([p for p in problems if p["kind"] == "method"]) == (refused is not None), method
    for mix in ({"swim": "daniels"}, {"run": "coggan"}, {"ride": "css"}):
        chosen = {"sport": "triathlon", "distance": "full", "method": "friel", "sport_methods": mix}
        problems = plan_builder.choice_problems(audit.engine, chosen, [], defs)
        assert [p["kind"] for p in problems] == ["sport_methods"], mix


def test_a_method_is_offered_only_for_the_goals_it_plans_whole(audit) -> None:
    found = {m["id"]: m for m in plan_methods.offered(audit.engine, "triathlon", "full")}
    for method in SINGLE_SPORT:
        assert method in found and not found[method]["fits"], method
        assert "triathlon" not in found[method]["sports"], method
    assert found["friel"]["fits"] and "triathlon" in found["friel"]["sports"]
    swim = {m["id"]: m for m in plan_methods.offered(audit.engine, "swim", "1500m")}
    assert swim["css"]["fits"] and not swim["daniels"]["fits"]


def test_the_matrix_declares_no_triathlon_for_a_single_sport_method() -> None:
    for method in SINGLE_SPORT:
        assert "triathlon" not in {s for s, _ in plan_audit.declared(DEFS[method], DEFS)}
    cases = plan_audit.base_cases(DEFS)
    whole = [c for c in cases if c.sport == "triathlon"]
    assert whole and not {c.method for c in whole} & set(SINGLE_SPORT)
