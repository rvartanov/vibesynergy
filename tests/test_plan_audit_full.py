"""#290 phase C: the full matrix of the plan builder audit, run weekly by
``.github/workflows/plan-audit.yml`` (``VIBESYNERGY_AUDIT_FULL=1``) and skipped otherwise.

The full set (``plan_audit.full``: the fast set plus a seeded sample of the whole cross
product) runs per method on the same knowledge base as ``test_plan_audit.py``. Its known
failures are kept here, apart from the fast set's ``KNOWN_FAILURES``: per method and
invariant the number of failing cases. The run fails on a new failure (an invariant not
listed for that method, or more failing cases than listed); a known one that fails in fewer
cases or passes is only reported, so a builder fix never breaks the weekly run. With
``VIBESYNERGY_AUDIT_OUT`` set, each method's report is written there as JSON (the workflow
keeps it as an artifact). All athletes, races and moments are made up."""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

import pytest
from test_plan_audit import DEFS, METHODS, SYNTHETIC

from vibesynergy.query import plan_audit

RUN = os.environ.get("VIBESYNERGY_AUDIT_FULL") == "1"


class KnownFull(NamedTuple):
    method: str
    invariant: str
    cases: int
    errors: int  # how many of those cases fail it as an error, the rest as a warning


# KNOWN_FULL: the failures of the full set (fast set and the seeded sample) on the seed KB:
# per method and invariant the failing cases and how many of them fail as an error (#678 P02).
# Lower or remove a line when a fix lands; the weekly run reports which ones went down. A
# warning that turns into an error raises ``errors`` and fails the run, also when the number
# of cases is the same.
KNOWN_FULL: list[KnownFull] = [
    KnownFull("8020", "day.one_hard", 15, 15),
    KnownFull("8020", "input.named", 3, 3),
    KnownFull("8020", "intensity.split", 56, 0),
    KnownFull("8020", "long.race_practice", 1, 0),
    KnownFull("8020", "long.reaches_distance", 5, 0),
    KnownFull("8020", "long.reaches_max", 3, 0),
    KnownFull("8020", "prefs.honoured", 10, 0),
    KnownFull("8020", "race.week_load", 2, 2),
    KnownFull("8020", "revise.local", 1, 1),
    KnownFull("8020", "season.phase_weeks", 21, 0),
    KnownFull("8020", "swim.continuous", 4, 0),
    KnownFull("8020", "test.retest_due", 2, 0),
    KnownFull("8020", "week.complete", 6, 3),
    KnownFull("8020", "week.hours", 17, 6),
    KnownFull("8020", "week.hours_cap", 1, 0),
    KnownFull("8020", "week.hours_fields", 14, 3),
    KnownFull("8020", "workout.progression", 3, 0),
    KnownFull("8020", "workout.variety", 45, 0),
    KnownFull("block", "day.one_hard", 31, 31),
    KnownFull("block", "input.named", 3, 3),
    KnownFull("block", "intensity.split", 48, 0),
    KnownFull("block", "long.reaches_distance", 1, 0),
    KnownFull("block", "long.reaches_max", 1, 0),
    KnownFull("block", "prefs.honoured", 9, 0),
    KnownFull("block", "season.phase_weeks", 25, 0),
    KnownFull("block", "session.limits", 3, 0),
    KnownFull("block", "strength.dose", 1, 1),
    KnownFull("block", "swim.css_set", 1, 0),
    KnownFull("block", "test.retest_due", 1, 0),
    KnownFull("block", "week.complete", 10, 5),
    KnownFull("block", "week.hours", 19, 16),
    KnownFull("block", "week.hours_cap", 3, 0),
    KnownFull("block", "week.hours_fields", 13, 3),
    KnownFull("block", "workout.progression", 6, 0),
    KnownFull("coggan", "day.one_hard", 28, 28),
    KnownFull("coggan", "hard.before_race", 5, 0),
    KnownFull("coggan", "input.named", 3, 3),
    KnownFull("coggan", "intensity.split", 46, 0),
    KnownFull("coggan", "long.race_practice", 1, 0),
    KnownFull("coggan", "long.reaches_distance", 2, 0),
    KnownFull("coggan", "long.reaches_max", 2, 0),
    KnownFull("coggan", "prefs.honoured", 14, 0),
    KnownFull("coggan", "race.week_load", 2, 2),
    KnownFull("coggan", "season.phase_weeks", 26, 0),
    KnownFull("coggan", "session.limits", 4, 0),
    KnownFull("coggan", "strength.dose", 18, 18),
    KnownFull("coggan", "swim.continuous", 2, 0),
    KnownFull("coggan", "test.retest_due", 7, 0),
    KnownFull("coggan", "week.complete", 20, 8),
    KnownFull("coggan", "week.hours", 31, 26),
    KnownFull("coggan", "week.hours_cap", 10, 0),
    KnownFull("coggan", "week.hours_fields", 19, 7),
    KnownFull("coggan", "workout.progression", 4, 0),
    KnownFull("coggan", "workout.variety", 37, 0),
    KnownFull("css", "input.named", 3, 3),
    KnownFull("css", "intensity.split", 47, 0),
    KnownFull("css", "long.reaches_distance", 5, 0),
    KnownFull("css", "long.reaches_max", 3, 0),
    KnownFull("css", "prefs.honoured", 7, 0),
    KnownFull("css", "race.week_load", 4, 4),
    KnownFull("css", "revise.local", 1, 1),
    KnownFull("css", "season.phase_weeks", 21, 0),
    KnownFull("css", "swim.continuous", 4, 0),
    KnownFull("css", "week.complete", 11, 8),
    KnownFull("css", "week.hours", 16, 12),
    KnownFull("css", "week.hours_fields", 15, 7),
    KnownFull("css", "workout.progression", 3, 0),
    KnownFull("css", "workout.variety", 31, 0),
    KnownFull("daniels", "day.one_hard", 6, 6),
    KnownFull("daniels", "input.named", 3, 3),
    KnownFull("daniels", "long.race_practice", 1, 0),
    KnownFull("daniels", "long.reaches_distance", 3, 0),
    KnownFull("daniels", "long.reaches_max", 3, 0),
    KnownFull("daniels", "prefs.honoured", 1, 0),
    KnownFull("daniels", "season.phase_weeks", 22, 0),
    KnownFull("daniels", "session.limits", 8, 0),
    KnownFull("daniels", "strength.dose", 8, 8),
    KnownFull("daniels", "test.retest_due", 3, 0),
    KnownFull("daniels", "week.complete", 14, 5),
    KnownFull("daniels", "week.hours", 30, 15),
    KnownFull("daniels", "week.hours_cap", 1, 0),
    KnownFull("daniels", "week.hours_fields", 28, 9),
    KnownFull("daniels", "workout.adds_up", 30, 0),
    KnownFull("daniels", "workout.progression", 3, 0),
    KnownFull("daniels", "workout.variety", 13, 0),
    KnownFull("friel", "day.one_hard", 17, 17),
    KnownFull("friel", "input.named", 3, 3),
    KnownFull("friel", "intensity.split", 26, 0),
    KnownFull("friel", "long.race_practice", 1, 0),
    KnownFull("friel", "long.reaches_distance", 14, 0),
    KnownFull("friel", "long.reaches_max", 3, 0),
    KnownFull("friel", "prefs.honoured", 11, 0),
    KnownFull("friel", "race.week_load", 2, 2),
    KnownFull("friel", "season.phase_weeks", 25, 0),
    KnownFull("friel", "session.limits", 1, 0),
    KnownFull("friel", "strength.after_key", 3, 3),
    KnownFull("friel", "strength.dose", 2, 2),
    KnownFull("friel", "swim.continuous", 15, 0),
    KnownFull("friel", "swim.css_set", 37, 0),
    KnownFull("friel", "test.retest_due", 2, 0),
    KnownFull("friel", "week.complete", 4, 1),
    KnownFull("friel", "week.hours", 13, 2),
    KnownFull("friel", "week.hours_fields", 13, 2),
    KnownFull("friel", "workout.progression", 7, 0),
    KnownFull("friel", "workout.variety", 47, 0),
    KnownFull("hansons", "day.one_hard", 1, 1),
    KnownFull("hansons", "input.named", 3, 3),
    KnownFull("hansons", "long.race_practice", 23, 0),
    KnownFull("hansons", "long.reaches_distance", 16, 0),
    KnownFull("hansons", "long.reaches_max", 13, 0),
    KnownFull("hansons", "prefs.honoured", 5, 0),
    KnownFull("hansons", "season.phase_weeks", 30, 0),
    KnownFull("hansons", "session.limits", 4, 0),
    KnownFull("hansons", "strength.dose", 6, 6),
    KnownFull("hansons", "week.complete", 25, 12),
    KnownFull("hansons", "week.hours", 14, 3),
    KnownFull("hansons", "week.hours_cap", 1, 0),
    KnownFull("hansons", "week.hours_fields", 13, 2),
    KnownFull("hansons", "workout.progression", 1, 0),
    KnownFull("hansons", "workout.variety", 8, 0),
    KnownFull("lydiard", "day.one_hard", 1, 1),
    KnownFull("lydiard", "input.named", 3, 3),
    KnownFull("lydiard", "intensity.split", 24, 0),
    KnownFull("lydiard", "long.race_practice", 1, 0),
    KnownFull("lydiard", "long.reaches_distance", 3, 0),
    KnownFull("lydiard", "long.reaches_max", 3, 0),
    KnownFull("lydiard", "prefs.honoured", 16, 0),
    KnownFull("lydiard", "season.phase_weeks", 50, 0),
    KnownFull("lydiard", "session.limits", 7, 0),
    KnownFull("lydiard", "strength.dose", 4, 4),
    KnownFull("lydiard", "test.retest_due", 4, 0),
    KnownFull("lydiard", "week.complete", 36, 7),
    KnownFull("lydiard", "week.hours", 25, 11),
    KnownFull("lydiard", "week.hours_cap", 1, 0),
    KnownFull("lydiard", "week.hours_fields", 24, 10),
    KnownFull("lydiard", "workout.adds_up", 48, 0),
    KnownFull("lydiard", "workout.variety", 18, 0),
    KnownFull("maf", "day.one_hard", 13, 13),
    KnownFull("maf", "input.named", 3, 3),
    KnownFull("maf", "long.race_practice", 1, 0),
    KnownFull("maf", "long.reaches_distance", 15, 0),
    KnownFull("maf", "long.reaches_max", 15, 0),
    KnownFull("maf", "prefs.honoured", 6, 0),
    KnownFull("maf", "race.week_load", 1, 1),
    KnownFull("maf", "season.phase_weeks", 26, 0),
    KnownFull("maf", "session.limits", 3, 0),
    KnownFull("maf", "strength.dose", 4, 4),
    KnownFull("maf", "swim.continuous", 12, 0),
    KnownFull("maf", "swim.css_set", 3, 0),
    KnownFull("maf", "test.retest_due", 3, 0),
    KnownFull("maf", "week.complete", 5, 2),
    KnownFull("maf", "week.hours", 20, 8),
    KnownFull("maf", "week.hours_cap", 5, 0),
    KnownFull("maf", "week.hours_fields", 19, 5),
    KnownFull("maf", "workout.variety", 17, 0),
    KnownFull("norwegian", "day.one_hard", 51, 51),
    KnownFull("norwegian", "input.named", 3, 3),
    KnownFull("norwegian", "intensity.split", 52, 0),
    KnownFull("norwegian", "long.race_practice", 1, 0),
    KnownFull("norwegian", "long.reaches_distance", 10, 0),
    KnownFull("norwegian", "long.reaches_max", 7, 0),
    KnownFull("norwegian", "prefs.honoured", 11, 0),
    KnownFull("norwegian", "revise.local", 1, 1),
    KnownFull("norwegian", "season.phase_weeks", 23, 0),
    KnownFull("norwegian", "session.limits", 2, 0),
    KnownFull("norwegian", "swim.continuous", 9, 0),
    KnownFull("norwegian", "swim.css_set", 1, 0),
    KnownFull("norwegian", "test.retest_due", 2, 0),
    KnownFull("norwegian", "week.complete", 28, 5),
    KnownFull("norwegian", "week.hours", 11, 4),
    KnownFull("norwegian", "week.hours_cap", 4, 0),
    KnownFull("norwegian", "week.hours_fields", 10, 1),
    KnownFull("norwegian", "workout.variety", 45, 0),
    KnownFull("pfitzinger", "day.one_hard", 5, 5),
    KnownFull("pfitzinger", "input.named", 3, 3),
    KnownFull("pfitzinger", "intensity.split", 38, 0),
    KnownFull("pfitzinger", "long.reaches_distance", 5, 0),
    KnownFull("pfitzinger", "long.reaches_max", 3, 0),
    KnownFull("pfitzinger", "prefs.honoured", 10, 0),
    KnownFull("pfitzinger", "season.phase_weeks", 30, 0),
    KnownFull("pfitzinger", "session.limits", 9, 0),
    KnownFull("pfitzinger", "strength.dose", 6, 6),
    KnownFull("pfitzinger", "test.retest_due", 2, 0),
    KnownFull("pfitzinger", "week.complete", 12, 3),
    KnownFull("pfitzinger", "week.hours", 18, 1),
    KnownFull("pfitzinger", "week.hours_cap", 1, 0),
    KnownFull("pfitzinger", "week.hours_fields", 17, 0),
    KnownFull("pfitzinger", "workout.adds_up", 2, 0),
    KnownFull("pfitzinger", "workout.progression", 7, 0),
    KnownFull("pfitzinger", "workout.variety", 9, 0),
    KnownFull("polarised", "day.one_hard", 11, 11),
    KnownFull("polarised", "input.named", 3, 3),
    KnownFull("polarised", "intensity.split", 57, 0),
    KnownFull("polarised", "long.race_practice", 1, 0),
    KnownFull("polarised", "long.reaches_distance", 4, 0),
    KnownFull("polarised", "long.reaches_max", 3, 0),
    KnownFull("polarised", "prefs.honoured", 13, 0),
    KnownFull("polarised", "race.week_load", 2, 2),
    KnownFull("polarised", "revise.local", 1, 1),
    KnownFull("polarised", "season.phase_weeks", 24, 0),
    KnownFull("polarised", "session.limits", 1, 0),
    KnownFull("polarised", "strength.after_key", 6, 6),
    KnownFull("polarised", "strength.dose", 3, 3),
    KnownFull("polarised", "swim.continuous", 4, 0),
    KnownFull("polarised", "test.retest_due", 1, 0),
    KnownFull("polarised", "week.complete", 4, 1),
    KnownFull("polarised", "week.hours", 13, 3),
    KnownFull("polarised", "week.hours_fields", 12, 2),
    KnownFull("polarised", "workout.progression", 8, 0),
    KnownFull("polarised", "workout.variety", 44, 0),
    KnownFull("pyramidal", "day.one_hard", 16, 16),
    KnownFull("pyramidal", "input.named", 3, 3),
    KnownFull("pyramidal", "intensity.split", 54, 0),
    KnownFull("pyramidal", "long.race_practice", 1, 0),
    KnownFull("pyramidal", "long.reaches_distance", 14, 0),
    KnownFull("pyramidal", "long.reaches_max", 10, 0),
    KnownFull("pyramidal", "prefs.honoured", 17, 0),
    KnownFull("pyramidal", "revise.local", 1, 1),
    KnownFull("pyramidal", "season.phase_weeks", 19, 0),
    KnownFull("pyramidal", "session.limits", 3, 0),
    KnownFull("pyramidal", "strength.after_key", 6, 6),
    KnownFull("pyramidal", "strength.dose", 7, 7),
    KnownFull("pyramidal", "swim.continuous", 14, 0),
    KnownFull("pyramidal", "swim.css_set", 1, 0),
    KnownFull("pyramidal", "test.retest_due", 2, 0),
    KnownFull("pyramidal", "week.complete", 6, 2),
    KnownFull("pyramidal", "week.hours", 22, 7),
    KnownFull("pyramidal", "week.hours_cap", 4, 0),
    KnownFull("pyramidal", "week.hours_fields", 21, 3),
    KnownFull("pyramidal", "workout.progression", 7, 0),
    KnownFull("pyramidal", "workout.variety", 45, 0),
    KnownFull("reverse", "day.one_hard", 27, 27),
    KnownFull("reverse", "hard.before_race", 2, 0),
    KnownFull("reverse", "hard.spacing", 1, 1),
    KnownFull("reverse", "input.named", 3, 3),
    KnownFull("reverse", "intensity.split", 19, 0),
    KnownFull("reverse", "long.reaches_distance", 15, 0),
    KnownFull("reverse", "long.reaches_max", 15, 0),
    KnownFull("reverse", "prefs.honoured", 5, 0),
    KnownFull("reverse", "season.phase_weeks", 25, 0),
    KnownFull("reverse", "session.limits", 8, 0),
    KnownFull("reverse", "strength.dose", 6, 6),
    KnownFull("reverse", "swim.continuous", 15, 0),
    KnownFull("reverse", "swim.css_set", 3, 0),
    KnownFull("reverse", "test.retest_due", 6, 0),
    KnownFull("reverse", "week.complete", 13, 7),
    KnownFull("reverse", "week.hours", 26, 14),
    KnownFull("reverse", "week.hours_cap", 8, 0),
    KnownFull("reverse", "week.hours_fields", 22, 5),
    KnownFull("reverse", "workout.progression", 2, 0),
    KnownFull("reverse", "workout.variety", 34, 0),
    KnownFull("stayfit", "day.one_hard", 13, 13),
    KnownFull("stayfit", "input.named", 3, 3),
    KnownFull("stayfit", "intensity.split", 24, 0),
    KnownFull("stayfit", "long.race_practice", 1, 0),
    KnownFull("stayfit", "long.reaches_distance", 14, 0),
    KnownFull("stayfit", "long.reaches_max", 12, 0),
    KnownFull("stayfit", "prefs.honoured", 18, 0),
    KnownFull("stayfit", "race.week_load", 4, 4),
    KnownFull("stayfit", "season.phase_weeks", 25, 0),
    KnownFull("stayfit", "session.limits", 3, 0),
    KnownFull("stayfit", "strength.dose", 16, 16),
    KnownFull("stayfit", "swim.continuous", 11, 0),
    KnownFull("stayfit", "test.retest_due", 6, 0),
    KnownFull("stayfit", "week.complete", 9, 1),
    KnownFull("stayfit", "week.hours", 33, 21),
    KnownFull("stayfit", "week.hours_cap", 8, 0),
    KnownFull("stayfit", "week.hours_fields", 21, 5),
    KnownFull("stayfit", "workout.progression", 4, 0),
    KnownFull("stayfit", "workout.variety", 37, 0),
]


def counts(outcomes: list[plan_audit.Outcome]) -> dict[str, tuple[int, int]]:
    """Per invariant the failing cases and how many fail it as an error (a case counts once,
    with its highest severity)."""
    found: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for o in outcomes:
        worst = {}
        for f in o.failures:
            if worst.get(f.invariant) != "error":
                worst[f.invariant] = f.severity
        for inv, severity in worst.items():
            found[inv][0] += 1
            found[inv][1] += severity == "error"
    return {inv: (n, e) for inv, (n, e) in found.items()}


def _known() -> dict[tuple[str, str], tuple[int, int]]:
    return {(k.method, k.invariant): (k.cases, k.errors) for k in KNOWN_FULL}


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("full"), missing=SYNTHETIC) as rt:
        yield rt


def compare(
    method: str,
    found: dict[str, tuple[int, int]],
    known: dict[tuple[str, str], tuple[int, int]],
) -> tuple[list[str], list[str]]:
    """(new failures, known ones that went down) of one method's run. ``found`` and
    ``known`` give per invariant ``(failing cases, of them as an error)``."""
    new, better = [], []
    mine = {inv: counts for (m, inv), counts in known.items() if m == method}
    for inv in sorted(set(found) | set(mine)):
        now, was = found.get(inv, (0, 0)), mine.get(inv)
        if was is None:
            new.append(f"new failure {inv} in {now[0]} cases ({now[1]} as error)")
        elif now[0] > was[0]:
            new.append(f"{inv}: {now[0]} cases now, {was[0]} known")
        elif now[1] > was[1]:
            new.append(f"{inv}: {now[1]} cases fail as an error now, {was[1]} known")
        elif now < was:
            better.append(
                f"{inv}: {now[0]} cases ({now[1]} as error) now, {was[0]} ({was[1]}) known "
                "(lower its line)"
            )
    return new, better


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
    found = counts(outcomes)
    new, better = compare(method, found, _known())
    for line in better:
        print(f"{method}: {line}")
    lines = "\n".join(
        f'    KnownFull("{method}", "{inv}", {n}, {e}),' for inv, (n, e) in sorted(found.items())
    )
    assert not new, "\n".join(new) + "\nKnown lines now:\n" + lines


def test_the_full_known_list_is_well_formed() -> None:
    """One line per method and invariant, of a season method, with failing cases, of which
    none or some fail as an error."""
    pairs = [(k.method, k.invariant) for k in KNOWN_FULL]
    assert len(pairs) == len(set(pairs))
    assert all(k.method in METHODS and k.cases > 0 for k in KNOWN_FULL)
    assert all(0 <= k.errors <= k.cases for k in KNOWN_FULL)
    assert pairs == sorted(pairs)


def test_only_a_new_or_larger_failure_fails_the_full_run() -> None:
    known = {("polarised", "week.hours"): (30, 20), ("polarised", "intensity.split"): (5, 5)}
    new, better = compare("polarised", {"week.hours": (30, 20), "intensity.split": (3, 3)}, known)
    assert new == []
    assert better == ["intensity.split: 3 cases (3 as error) now, 5 (5) known (lower its line)"]
    new, _ = compare("polarised", {"week.hours": (31, 20), "day.load": (2, 1)}, known)
    assert new == [
        "new failure day.load in 2 cases (1 as error)",
        "week.hours: 31 cases now, 30 known",
    ]


def test_a_warning_that_becomes_an_error_fails_the_run_at_the_same_case_count() -> None:
    known = {("polarised", "week.hours"): (30, 20)}
    new, better = compare("polarised", {"week.hours": (30, 21)}, known)
    assert new == ["week.hours: 21 cases fail as an error now, 20 known"] and better == []
    # An error that becomes a warning is only reported.
    new, better = compare("polarised", {"week.hours": (30, 19)}, known)
    assert new == [] and len(better) == 1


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
