"""#290 phase C: the full matrix of the plan builder audit, run weekly by
``.github/workflows/plan-audit.yml`` (``VIBESYNERGY_AUDIT_FULL=1``) and skipped otherwise.

The full set (``plan_audit.full``: the fast set plus a seeded sample of the whole cross
product) runs per method on the same knowledge base as ``test_plan_audit.py``. Its known
failures are kept here, apart from the fast set's ``KNOWN_FAILURES``: per method and
invariant the failing cases (``tests/audit_known_full.json``, with an owner and an end date
each). The run fails on a new failure (an invariant not listed for that method, or a failing
case that is not listed, also when the count is the same); a known case that passes is only
reported, so a builder fix never breaks the weekly run. With
``VIBESYNERGY_AUDIT_OUT`` set, each method's report is written there as JSON (the workflow
keeps it as an artifact). All athletes, races and moments are made up."""

from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import NamedTuple

import pytest
from test_plan_audit import DEFS, METHODS, SYNTHETIC

from vibesynergy.query import plan_audit

RUN = os.environ.get("VIBESYNERGY_AUDIT_FULL") == "1"


class KnownFull(NamedTuple):
    """One exception: a method and invariant that fail on the cases listed, who owns it and
    when it ends. A case that fails and is not listed is new, also when the count is equal."""

    method: str
    invariant: str
    owner: str
    ends: date
    why: str
    cases: dict[str, str]  # case id -> its highest severity ("error" or "warning")


# The failures of the full set (fast set and the seeded sample) on the seed KB, per case
# (#811, #678 P02): ``tests/audit_known_full.json`` has per method and invariant the failing
# case ids, those that fail as an error, an owner, an end date and the reason. A fix that
# makes a case pass is reported (remove it from the file); a case that fails and is not in
# the file, or a warning that becomes an error, fails the weekly run, so a new failure never
# replaces a fixed one unseen. An exception past its end date fails the weekly run too.
KNOWN_FILE = Path(__file__).parent / "audit_known_full.json"


def load_known(path: Path = KNOWN_FILE) -> list[KnownFull]:
    raw = json.loads(path.read_text())
    out = []
    for method, invariants in sorted(raw.items()):
        for invariant, row in sorted(invariants.items()):
            errors = set(row["errors"])
            cases = {c: "error" if c in errors else "warning" for c in row["cases"]}
            ends = date.fromisoformat(row["ends"])
            out.append(KnownFull(method, invariant, row["owner"], ends, row["why"], cases))
    return out


KNOWN_FULL: list[KnownFull] = load_known()


def found_cases(outcomes: list[plan_audit.Outcome]) -> dict[str, dict[str, str]]:
    """Per invariant the failing case ids with the case's highest severity."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    for o in outcomes:
        worst: dict[str, str] = {}
        for f in o.failures:
            if worst.get(f.invariant) != "error":
                worst[f.invariant] = f.severity
        for inv, severity in worst.items():
            found[inv][o.case.id] = severity
    return dict(found)


def counts(outcomes: list[plan_audit.Outcome]) -> dict[str, tuple[int, int]]:
    """Per invariant the failing cases and how many fail it as an error (a case counts once,
    with its highest severity)."""
    found: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for o in outcomes:
        worst: dict[str, str] = {}
        for f in o.failures:
            if worst.get(f.invariant) != "error":
                worst[f.invariant] = f.severity
        for inv, severity in worst.items():
            found[inv][0] += 1
            found[inv][1] += severity == "error"
    return {inv: (n, e) for inv, (n, e) in found.items()}


def _known() -> dict[tuple[str, str], dict[str, str]]:
    return {(k.method, k.invariant): k.cases for k in KNOWN_FULL}


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("full"), missing=SYNTHETIC) as rt:
        yield rt


def compare(
    method: str,
    found: dict[str, dict[str, str]],
    known: dict[tuple[str, str], dict[str, str]],
) -> tuple[list[str], list[str]]:
    """(new failures, known ones that went down) of one method's run, per case. ``found``
    and ``known`` give per invariant the failing case ids with their severity. A failing
    case that is not known is new, whatever the count; a known case that now fails as an
    error instead of a warning is new too."""
    new, better = [], []
    mine = {inv: ids for (m, inv), ids in known.items() if m == method}
    for inv in sorted(set(found) | set(mine)):
        now, was = found.get(inv, {}), mine.get(inv)
        if was is None:
            new.append(f"new failure {inv} in {len(now)} cases, e.g. {sorted(now)[0]}")
            continue
        added = sorted(set(now) - set(was))
        if added:
            new.append(f"{inv}: {len(added)} failing cases not known, e.g. {added[0]}")
        worse = sorted(c for c in set(now) & set(was) if now[c] == "error" and was[c] != "error")
        if worse:
            new.append(f"{inv}: {len(worse)} cases fail as an error now, e.g. {worse[0]}")
        gone = sorted(set(was) - set(now))
        if gone:
            better.append(f"{inv}: {len(gone)} known cases pass now, e.g. {gone[0]} (remove them)")
    return new, better


def expired(known: list[KnownFull], today: date) -> list[str]:
    """The exceptions whose end date has passed: fix them or renew them on purpose."""
    return [
        f"{k.method} {k.invariant} ({k.owner}) ended {k.ends.isoformat()}"
        for k in known
        if k.ends < today
    ]


@pytest.mark.skipif(not RUN, reason="the full matrix runs weekly (VIBESYNERGY_AUDIT_FULL=1)")
@pytest.mark.parametrize("method", METHODS)
def test_full_matrix_has_no_new_failures(audit, method: str) -> None:
    cases = [c for c in plan_audit.full(DEFS) if c.method == method]
    assert cases, f"no full cases for {method}"
    outcomes = plan_audit.run(audit, cases)
    out = os.environ.get("VIBESYNERGY_AUDIT_OUT")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / f"{method}.json").write_text(plan_audit.report_json(outcomes))
    found = found_cases(outcomes)
    new, better = compare(method, found, _known())
    for line in better:
        print(f"{method}: {line}")
    late = expired([k for k in KNOWN_FULL if k.method == method], date.today())
    cases_now = json.dumps({inv: sorted(ids) for inv, ids in sorted(found.items())})
    assert not new and not late, "\n".join(new + late) + "\nCases now: " + cases_now


def test_the_full_known_list_is_well_formed() -> None:
    """One entry per method and invariant, of a season method, with failing cases (the ones
    that fail as an error among them), an owner, an end date and a reason."""
    pairs = [(k.method, k.invariant) for k in KNOWN_FULL]
    assert len(pairs) == len(set(pairs))
    assert all(k.method in METHODS and k.cases for k in KNOWN_FULL)
    assert all(k.owner.strip() and k.why.strip() for k in KNOWN_FULL)
    raw = json.loads(KNOWN_FILE.read_text())
    for method, invariants in raw.items():
        for inv, row in invariants.items():
            assert set(row["errors"]) <= set(row["cases"]), (method, inv)
            assert row["cases"] == sorted(row["cases"]), (method, inv)
            assert all(c.startswith(f"{method}:") for c in row["cases"]), (method, inv)
    assert pairs == sorted(pairs)


def test_a_case_that_replaces_a_fixed_one_fails_the_full_run() -> None:
    """The count stays the same when A is fixed and B breaks: B is new, A is reported."""
    known = {("polarised", "week.hours"): {"polarised:a": "error"}}
    new, better = compare("polarised", {"week.hours": {"polarised:b": "error"}}, known)
    assert new == ["week.hours: 1 failing cases not known, e.g. polarised:b"]
    assert better == ["week.hours: 1 known cases pass now, e.g. polarised:a (remove them)"]


def test_only_a_new_case_or_a_new_invariant_fails_the_full_run() -> None:
    known = {("polarised", "week.hours"): {"p:a": "error", "p:b": "warning"}}
    new, better = compare("polarised", {"week.hours": {"p:a": "error"}}, known)
    assert new == [] and len(better) == 1
    found = {"week.hours": {"p:a": "error"}, "day.load": {"p:c": "error"}}
    new, _ = compare("polarised", found, known)
    assert new == ["new failure day.load in 1 cases, e.g. p:c"]


def test_a_warning_that_becomes_an_error_fails_the_run_at_the_same_case_count() -> None:
    known = {("polarised", "week.hours"): {"p:a": "warning"}}
    new, better = compare("polarised", {"week.hours": {"p:a": "error"}}, known)
    assert new == ["week.hours: 1 cases fail as an error now, e.g. p:a"] and better == []
    # An error that becomes a warning is not new.
    known = {("polarised", "week.hours"): {"p:a": "error"}}
    new, better = compare("polarised", {"week.hours": {"p:a": "warning"}}, known)
    assert new == [] and better == []


def test_an_exception_past_its_end_date_is_named() -> None:
    cases = {"p:a": "error"}
    known = [
        KnownFull("polarised", "week.hours", "plan builder", date(2027, 1, 1), "why", cases),
        KnownFull("polarised", "week.complete", "plan builder", date(2028, 1, 1), "why", cases),
    ]
    assert expired(known, date(2027, 6, 1)) == [
        "polarised week.hours (plan builder) ended 2027-01-01"
    ]


def test_counts_use_the_highest_severity_once_per_case() -> None:
    from test_plan_audit_report import BIG, SMALL, _fail, _outcome

    found = counts(
        [
            _outcome(
                SMALL, _fail(SMALL, "week.hours", "warning"), _fail(SMALL, "week.hours", "error")
            ),
            _outcome(
                SMALL, _fail(SMALL, "week.hours", "error"), _fail(SMALL, "week.hours", "error")
            ),
            _outcome(
                BIG, _fail(BIG, "week.hours", "warning"), _fail(BIG, "season.ramp", "warning")
            ),
        ]
    )
    assert found == {"week.hours": (3, 2), "season.ramp": (1, 0)}


def test_two_cases_that_swap_outcome_are_one_known_failure_and_one_overview_line() -> None:
    """The count stays 1 when A is fixed and B breaks; the identity is the fast set's digest
    and the report's overview (``tests/test_plan_audit_report.py``)."""
    from test_plan_audit_report import BIG, SMALL, _fail, _outcome

    first = [_outcome(SMALL, _fail(SMALL, "week.hours", "error")), _outcome(BIG)]
    second = [_outcome(SMALL), _outcome(BIG, _fail(BIG, "week.hours", "error"))]
    assert counts(first) == counts(second) == {"week.hours": (1, 1)}
    found = plan_audit.overview(plan_audit.summary(first), plan_audit.summary(second))
    assert len(found["resolved"]) == len(found["new"]) == 1


@pytest.mark.skipif(not RUN, reason="the full matrix runs weekly (VIBESYNERGY_AUDIT_FULL=1)")
def test_the_knowledge_base_exceptions_have_not_ended() -> None:
    from test_plan_audit import KNOWN_KB_ENDS, KNOWN_KB_OWNER

    ends = date.fromisoformat(KNOWN_KB_ENDS)
    assert ends >= date.today(), f"the KB scan exceptions ({KNOWN_KB_OWNER}) ended {ends}"
