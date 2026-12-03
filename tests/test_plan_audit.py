"""#290 phase A: the plan builder audit on the seed knowledge base.

The fast set of the option matrix (``plan_audit.fast``) runs per method against the seed
texts in ``docs/plan-methods`` and the workout method's seed. There is no seed for the
season method, so it is put together from the synthetic season-method snippets the other
builder tests already use (limits, split, races, blocks and recent); no coaching value is
typed here.

Every failure the audit finds today is listed in ``KNOWN_FAILURES``: per method and
invariant the number of failing cases and a digest of their ids. The test is strict both
ways: a new failure fails it, and so does a known one that starts passing (phase B fixes
the builder or the KB, then removes its line). On a mismatch the test prints the lines to
paste. All athletes, races and moments are made up."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_long_sessions import LIMITS, SPLIT
from test_plan_methods import DOCS, _additions
from test_race_blocks import BLOCKS, SEASON
from test_recent_start import RECENT

from vibesynergy.query import plan_audit, plan_invariants, plan_methods, workout_method

SEASON_METHOD = SPLIT + LIMITS + SEASON + BLOCKS + RECENT


def articles() -> list[dict[str, Any]]:
    """The seed KB: the method articles, the workout method with the methods' shared
    templates, and the synthetic season method."""
    seed = workout_method.seed_body() or ""
    end = list(re.finditer(r"^```[ \t]*$", seed, re.M))[-1]
    out = [
        {
            "slug": "workout-method",
            "title": "Trainingsmethode",
            "topic": "workout-method",
            "body_md": seed[: end.start()] + _additions() + seed[end.start() :],
        },
        {
            "slug": "season-method",
            "title": "Seizoensmethode",
            "topic": "season-method",
            "body_md": f"# Seizoensmethode\n\n```toml\n{SEASON_METHOD}\n```\n",
        },
    ]
    for path in sorted(DOCS.glob("method-*.md")):
        body = path.read_text(encoding="utf-8")
        out.append(
            {
                "slug": path.stem,
                "title": body.splitlines()[0].lstrip("# "),
                "topic": plan_methods.TOPIC,
                "body_md": body,
            }
        )
    return out


def _seed_defs() -> dict[str, Any]:
    """The method definitions straight from the seed texts (for collecting the tests)."""
    return {
        d.id: d
        for d in (
            plan_methods.definition(
                {"slug": p.stem, "body_md": p.read_text(encoding="utf-8"), "version": 1}
            )
            for p in sorted(DOCS.glob("method-*.md"))
        )
    }


DEFS = _seed_defs()
FAST = plan_audit.fast(DEFS)
METHODS = plan_audit.season_methods(DEFS)


@dataclass(frozen=True)
class Known:
    """A failure the audit finds today: ``cases`` fast cases of ``method`` fail
    ``invariant``; ``digest`` names exactly which (``_digest``)."""

    method: str
    invariant: str
    cases: int
    digest: str
    note: str


def _digest(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:10]


# KNOWN_FAILURES: the failures of phase A, to be fixed in phase B (#290). Grouped by cause in
# the findings; one line per method and invariant. Remove or update a line when a fix lands.
KNOWN_FAILURES: list[Known] = []

# The knowledge base's own findings on the seed texts: (invariant, where).
KNOWN_KB: set[tuple[str, str]] = set()


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.scratch(articles(), where=tmp_path_factory.mktemp("audit")) as rt:
        yield rt


def _paste(method: str, found: dict[str, list[str]]) -> str:
    return "\n".join(
        f'    Known("{method}", "{inv}", {len(ids)}, "{_digest(ids)}", "..."),'
        for inv, ids in sorted(found.items())
    )


@pytest.mark.parametrize("method", METHODS)
def test_fast_matrix_matches_the_known_failures(audit, method: str) -> None:
    """The fast set of one method: exactly the known failures, no new ones, none fixed."""
    cases = [c for c in FAST if c.method == method]
    assert cases, f"no fast cases for {method}"
    outcomes = plan_audit.run(audit, cases)
    found: dict[str, list[str]] = defaultdict(list)
    for o in outcomes:
        for inv in sorted({f.invariant for f in o.failures}):
            found[inv].append(o.case.id)
    known = {k.invariant: k for k in KNOWN_FAILURES if k.method == method}
    problems = []
    for inv in sorted(set(found) | set(known)):
        ids = found.get(inv, [])
        k = known.get(inv)
        if k is None:
            problems.append(f"new failure {inv} in {len(ids)} cases, e.g. {ids[0]}")
        elif not ids:
            problems.append(f"{inv} passes now: remove its line")
        elif (len(ids), _digest(ids)) != (k.cases, k.digest):
            problems.append(f"{inv}: {len(ids)} cases now, {k.cases} known")
    assert not problems, "\n".join(problems) + "\nKnown lines now:\n" + _paste(method, found)


def test_kb_findings_match_the_known_ones(audit) -> None:
    found = {(f.invariant, f.where) for f in plan_audit.kb_findings(audit)}
    assert found == KNOWN_KB, f"new: {sorted(found - KNOWN_KB)}; fixed: {sorted(KNOWN_KB - found)}"


def test_every_invariant_has_an_id_a_severity_and_a_text() -> None:
    for ident, inv in plan_invariants.INVARIANTS.items():
        assert inv.id == ident and inv.severity in ("error", "warning") and inv.text.strip()


def test_the_matrix_is_reproducible_and_covers_every_declared_option() -> None:
    """The fast set is the same on every run; every method has each sport and distance it
    declares, its edge cases, and every pair of option levels appears in some case."""
    assert [c.id for c in plan_audit.fast(DEFS)] == [c.id for c in FAST]
    assert len({c.id for c in FAST}) == len(FAST)
    for method in METHODS:
        mine = {(c.sport, c.distance) for c in FAST if c.method == method and not c.expect}
        assert set(plan_audit.declared(DEFS[method])) <= mine
    levels = [dict(c.levels) for c in FAST if c.levels and "edge" not in dict(c.levels)]
    names = sorted(plan_audit.LEVELS)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            for va in plan_audit.LEVELS[a]:
                for vb in plan_audit.LEVELS[b]:
                    assert any(r.get(a) == va and r.get(b) == vb for r in levels), (a, va, b, vb)
    full = plan_audit.full(DEFS, sample=50)
    assert len(full) > len(FAST) and [c.id for c in full] == [
        c.id for c in plan_audit.full(DEFS, sample=50)
    ]


def test_a_case_reads_as_valid_builder_settings() -> None:
    from vibesynergy.query import plan_builder

    for case in FAST:
        if not case.expect or case.expect == ("short",):
            plan_builder.validate(case.settings())


# --- property-based: random, reproducible input; the invariants that must always hold ------

# The invariants no input may break, even before phase B: a crash, a non-deterministic
# season, training on a rest or race day, a fixed moment off its day, a "sometimes" moment
# that holds something, a workout the plan model cannot read or the watch cannot take.
ALWAYS = (
    "season.builds",
    "season.deterministic",
    "days.rest",
    "race.day_free",
    "fixed.optional_empty",
    "workout.parses",
    "workout.self_contained",
    "workout.targets",
)


@st.composite
def _rows(draw) -> dict[str, str]:
    row = {name: draw(st.sampled_from(values)) for name, values in plan_audit.LEVELS.items()}
    row["method"] = draw(st.sampled_from(METHODS))
    return row


@settings(
    max_examples=12,
    derandomize=True,
    deadline=None,
    database=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(row=_rows())
def test_random_input_keeps_the_invariants_that_always_hold(audit, row) -> None:
    (case,) = plan_audit._rows_to_cases(DEFS, [dict(row)])  # pyright: ignore[reportPrivateUsage]
    (outcome,) = plan_audit.run(audit, [case], revisions=False)
    broken = [f for f in outcome.failures if f.invariant in ALWAYS]
    assert not broken, (case.described(), [f.as_dict() for f in broken])
