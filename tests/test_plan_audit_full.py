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


# KNOWN_FULL: the failures of the full set (fast set and the seeded sample) on the seed KB.
# Lower or remove a line when a fix lands; the weekly run reports which ones went down.
KNOWN_FULL: list[KnownFull] = [
    KnownFull("8020", "input.named", 3),
    KnownFull("8020", "intensity.split", 55),
    KnownFull("8020", "long.reaches_distance", 3),
    KnownFull("8020", "prefs.honoured", 13),
    KnownFull("8020", "race.week_load", 2),
    KnownFull("8020", "season.phase_weeks", 21),
    KnownFull("8020", "season.ramp", 16),
    KnownFull("8020", "season.recovery", 23),
    KnownFull("8020", "week.complete", 5),
    KnownFull("8020", "week.hours", 58),
    KnownFull("8020", "workout.progression", 3),
    KnownFull("8020", "workout.variety", 45),
    KnownFull("block", "input.named", 3),
    KnownFull("block", "intensity.split", 48),
    KnownFull("block", "long.reaches_distance", 1),
    KnownFull("block", "prefs.honoured", 9),
    KnownFull("block", "season.phase_weeks", 25),
    KnownFull("block", "season.ramp", 45),
    KnownFull("block", "week.complete", 5),
    KnownFull("block", "week.hours", 50),
    KnownFull("block", "workout.progression", 7),
    KnownFull("coggan", "input.named", 3),
    KnownFull("coggan", "intensity.split", 46),
    KnownFull("coggan", "long.reaches_distance", 2),
    KnownFull("coggan", "prefs.honoured", 14),
    KnownFull("coggan", "race.week_load", 2),
    KnownFull("coggan", "season.phase_weeks", 26),
    KnownFull("coggan", "season.ramp", 13),
    KnownFull("coggan", "season.recovery", 41),
    KnownFull("coggan", "session.limits", 4),
    KnownFull("coggan", "week.complete", 15),
    KnownFull("coggan", "week.hours", 46),
    KnownFull("coggan", "workout.progression", 1),
    KnownFull("coggan", "workout.variety", 37),
    KnownFull("css", "input.named", 3),
    KnownFull("css", "intensity.split", 45),
    KnownFull("css", "long.reaches_distance", 3),
    KnownFull("css", "prefs.honoured", 5),
    KnownFull("css", "race.week_load", 4),
    KnownFull("css", "season.phase_weeks", 21),
    KnownFull("css", "season.ramp", 7),
    KnownFull("css", "season.recovery", 40),
    KnownFull("css", "week.complete", 11),
    KnownFull("css", "week.hours", 50),
    KnownFull("css", "workout.progression", 2),
    KnownFull("css", "workout.variety", 31),
    KnownFull("daniels", "input.named", 3),
    KnownFull("daniels", "long.reaches_distance", 3),
    KnownFull("daniels", "prefs.honoured", 1),
    KnownFull("daniels", "season.phase_weeks", 22),
    KnownFull("daniels", "season.ramp", 13),
    KnownFull("daniels", "season.recovery", 50),
    KnownFull("daniels", "session.limits", 8),
    KnownFull("daniels", "week.complete", 11),
    KnownFull("daniels", "week.hours", 50),
    KnownFull("daniels", "workout.adds_up", 30),
    KnownFull("daniels", "workout.progression", 3),
    KnownFull("daniels", "workout.variety", 17),
    KnownFull("friel", "input.named", 3),
    KnownFull("friel", "intensity.split", 23),
    KnownFull("friel", "long.reaches_distance", 7),
    KnownFull("friel", "prefs.honoured", 11),
    KnownFull("friel", "race.week_load", 2),
    KnownFull("friel", "season.phase_weeks", 25),
    KnownFull("friel", "season.ramp", 11),
    KnownFull("friel", "season.recovery", 47),
    KnownFull("friel", "session.limits", 1),
    KnownFull("friel", "week.complete", 3),
    KnownFull("friel", "week.hours", 57),
    KnownFull("friel", "workout.progression", 5),
    KnownFull("friel", "workout.variety", 47),
    KnownFull("hansons", "input.named", 3),
    KnownFull("hansons", "long.reaches_distance", 13),
    KnownFull("hansons", "prefs.honoured", 6),
    KnownFull("hansons", "race.week_load", 2),
    KnownFull("hansons", "season.phase_weeks", 30),
    KnownFull("hansons", "season.ramp", 1),
    KnownFull("hansons", "season.recovery", 13),
    KnownFull("hansons", "session.limits", 4),
    KnownFull("hansons", "week.complete", 25),
    KnownFull("hansons", "week.hours", 37),
    KnownFull("hansons", "workout.progression", 1),
    KnownFull("hansons", "workout.variety", 8),
    KnownFull("lydiard", "input.named", 3),
    KnownFull("lydiard", "intensity.split", 24),
    KnownFull("lydiard", "long.reaches_distance", 3),
    KnownFull("lydiard", "prefs.honoured", 16),
    KnownFull("lydiard", "season.phase_weeks", 50),
    KnownFull("lydiard", "season.ramp", 3),
    KnownFull("lydiard", "season.recovery", 9),
    KnownFull("lydiard", "session.limits", 7),
    KnownFull("lydiard", "week.complete", 36),
    KnownFull("lydiard", "week.hours", 50),
    KnownFull("lydiard", "workout.adds_up", 48),
    KnownFull("lydiard", "workout.variety", 18),
    KnownFull("maf", "input.named", 3),
    KnownFull("maf", "long.reaches_distance", 15),
    KnownFull("maf", "prefs.honoured", 8),
    KnownFull("maf", "season.phase_weeks", 26),
    KnownFull("maf", "season.ramp", 15),
    KnownFull("maf", "season.recovery", 45),
    KnownFull("maf", "session.limits", 3),
    KnownFull("maf", "test.not_with_long", 1),
    KnownFull("maf", "week.complete", 5),
    KnownFull("maf", "week.hours", 52),
    KnownFull("maf", "workout.variety", 17),
    KnownFull("norwegian", "input.named", 3),
    KnownFull("norwegian", "intensity.split", 52),
    KnownFull("norwegian", "long.reaches_distance", 10),
    KnownFull("norwegian", "prefs.honoured", 11),
    KnownFull("norwegian", "race.week_load", 1),
    KnownFull("norwegian", "season.phase_weeks", 23),
    KnownFull("norwegian", "season.ramp", 17),
    KnownFull("norwegian", "season.recovery", 38),
    KnownFull("norwegian", "session.limits", 2),
    KnownFull("norwegian", "week.complete", 27),
    KnownFull("norwegian", "week.hours", 52),
    KnownFull("norwegian", "workout.variety", 45),
    KnownFull("pfitzinger", "input.named", 3),
    KnownFull("pfitzinger", "intensity.split", 38),
    KnownFull("pfitzinger", "long.reaches_distance", 5),
    KnownFull("pfitzinger", "prefs.honoured", 9),
    KnownFull("pfitzinger", "revise.local", 1),
    KnownFull("pfitzinger", "season.phase_weeks", 30),
    KnownFull("pfitzinger", "season.recovery", 22),
    KnownFull("pfitzinger", "session.limits", 7),
    KnownFull("pfitzinger", "week.complete", 7),
    KnownFull("pfitzinger", "week.hours", 42),
    KnownFull("pfitzinger", "workout.adds_up", 1),
    KnownFull("pfitzinger", "workout.progression", 7),
    KnownFull("pfitzinger", "workout.variety", 17),
    KnownFull("polarised", "input.named", 3),
    KnownFull("polarised", "intensity.split", 57),
    KnownFull("polarised", "long.reaches_distance", 4),
    KnownFull("polarised", "prefs.honoured", 14),
    KnownFull("polarised", "race.week_load", 2),
    KnownFull("polarised", "season.phase_weeks", 24),
    KnownFull("polarised", "season.ramp", 16),
    KnownFull("polarised", "season.recovery", 44),
    KnownFull("polarised", "season.taper", 2),
    KnownFull("polarised", "session.limits", 1),
    KnownFull("polarised", "week.complete", 5),
    KnownFull("polarised", "week.hours", 58),
    KnownFull("polarised", "workout.progression", 8),
    KnownFull("polarised", "workout.variety", 44),
    KnownFull("pyramidal", "input.named", 3),
    KnownFull("pyramidal", "intensity.split", 56),
    KnownFull("pyramidal", "long.reaches_distance", 10),
    KnownFull("pyramidal", "prefs.honoured", 17),
    KnownFull("pyramidal", "season.phase_weeks", 19),
    KnownFull("pyramidal", "season.ramp", 17),
    KnownFull("pyramidal", "season.recovery", 42),
    KnownFull("pyramidal", "season.taper", 3),
    KnownFull("pyramidal", "session.limits", 3),
    KnownFull("pyramidal", "week.complete", 6),
    KnownFull("pyramidal", "week.hours", 59),
    KnownFull("pyramidal", "workout.progression", 4),
    KnownFull("pyramidal", "workout.variety", 45),
    KnownFull("reverse", "input.named", 3),
    KnownFull("reverse", "intensity.split", 21),
    KnownFull("reverse", "long.reaches_distance", 15),
    KnownFull("reverse", "prefs.honoured", 6),
    KnownFull("reverse", "season.phase_weeks", 25),
    KnownFull("reverse", "season.ramp", 10),
    KnownFull("reverse", "season.recovery", 14),
    KnownFull("reverse", "session.limits", 7),
    KnownFull("reverse", "week.complete", 9),
    KnownFull("reverse", "week.hours", 46),
    KnownFull("reverse", "workout.variety", 34),
    KnownFull("stayfit", "input.named", 3),
    KnownFull("stayfit", "intensity.split", 24),
    KnownFull("stayfit", "long.reaches_distance", 12),
    KnownFull("stayfit", "prefs.honoured", 18),
    KnownFull("stayfit", "race.week_load", 3),
    KnownFull("stayfit", "revise.local", 1),
    KnownFull("stayfit", "season.phase_weeks", 25),
    KnownFull("stayfit", "season.ramp", 25),
    KnownFull("stayfit", "session.limits", 4),
    KnownFull("stayfit", "week.complete", 6),
    KnownFull("stayfit", "week.hours", 59),
    KnownFull("stayfit", "workout.progression", 3),
    KnownFull("stayfit", "workout.variety", 37),
]


def _known() -> dict[tuple[str, str], int]:
    return {(k.method, k.invariant): k.cases for k in KNOWN_FULL}


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    with plan_audit.fresh_install(tmp_path_factory.mktemp("full"), missing=SYNTHETIC) as rt:
        yield rt


def compare(
    method: str, found: dict[str, int], known: dict[tuple[str, str], int]
) -> tuple[list[str], list[str]]:
    """(new failures, known ones that went down) of one method's run."""
    new, better = [], []
    mine = {inv: n for (m, inv), n in known.items() if m == method}
    for inv in sorted(set(found) | set(mine)):
        now, was = found.get(inv, 0), mine.get(inv)
        if was is None:
            new.append(f"new failure {inv} in {now} cases")
        elif now > was:
            new.append(f"{inv}: {now} cases now, {was} known")
        elif now < was:
            better.append(f"{inv}: {now} cases now, {was} known (lower its line)")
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
    found: dict[str, int] = defaultdict(int)
    for o in outcomes:
        for inv in {f.invariant for f in o.failures}:
            found[inv] += 1
    new, better = compare(method, found, _known())
    for line in better:
        print(f"{method}: {line}")
    lines = "\n".join(
        f'    KnownFull("{method}", "{inv}", {n}),' for inv, n in sorted(found.items())
    )
    assert not new, "\n".join(new) + "\nKnown lines now:\n" + lines


def test_the_full_known_list_is_well_formed() -> None:
    """One line per method and invariant, of a season method, with failing cases."""
    pairs = [(k.method, k.invariant) for k in KNOWN_FULL]
    assert len(pairs) == len(set(pairs))
    assert all(k.method in METHODS and k.cases > 0 for k in KNOWN_FULL)
    assert pairs == sorted(pairs)


def test_only_a_new_or_larger_failure_fails_the_full_run() -> None:
    known = {("polarised", "week.hours"): 30, ("polarised", "intensity.split"): 5}
    new, better = compare("polarised", {"week.hours": 30, "intensity.split": 3}, known)
    assert new == [] and better == ["intensity.split: 3 cases now, 5 known (lower its line)"]
    new, _ = compare("polarised", {"week.hours": 31, "day.load": 2}, known)
    assert new == ["new failure day.load in 2 cases", "week.hours: 31 cases now, 30 known"]
