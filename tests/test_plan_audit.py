"""#290 phase A: the plan builder audit on the seed knowledge base.

The fast set of the option matrix (``plan_audit.fast``) runs per method against the
knowledge base a fresh install gets (``plan_audit.fresh_install``, #290 phase C): the
product seeds with their rules once the repository has them (#331), before that the seed
texts in ``docs/plan-methods`` and the workout method's seed. While there is no seed for
the season method, it is put together from the synthetic season-method snippets the other
builder tests already use (limits, split, races, blocks and recent); no coaching value is
typed here.

Every failure the audit finds today is listed in ``KNOWN_FAILURES``: per method and
invariant the number of failing cases and a digest of their ids. The test is strict both
ways: a new failure fails it, and so does a known one that starts passing (phase B fixes
the builder or the KB, then removes its line). On a mismatch the test prints the lines to
paste. All athletes, races and moments are made up."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_long_sessions import KEY_LIMITS, LIMITS, SPLIT
from test_plan_methods import DOCS
from test_race_blocks import BLOCKS, SEASON
from test_recent_start import RECENT

from vibesynergy.query import plan_audit, plan_invariants, plan_methods

SEASON_METHOD = SPLIT + LIMITS + KEY_LIMITS + SEASON + BLOCKS + RECENT


# Added only while the KB a fresh install gets has no season method of its own.
SYNTHETIC = [
    {
        "slug": "season-method",
        "title": "Seizoensmethode",
        "topic": "season-method",
        "body_md": f"# Seizoensmethode\n\n```toml\n{SEASON_METHOD}\n```\n",
    }
]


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


# KNOWN_FAILURES: the failures of phase A, to be fixed in phase B (#290). One line per method
# and invariant; the note starts with the cause (F1, F2, ...) as the phase A findings group
# them. Remove or update a line when a fix lands.
KNOWN_FAILURES: list[Known] = [
    # 8020
    Known("8020", "input.named", 3, "d497edac05", "F2 hours/taper outside the method, not named"),
    Known("8020", "intensity.split", 29, "2cef913e7b", "F11 top intensity outside the tolerance"),
    Known(
        "8020", "long.reaches_distance", 3, "a263735f48", "F6 long sessions short of the KB target"
    ),
    Known("8020", "prefs.honoured", 3, "e65985813b", "F12 day/time preference not kept"),
    Known("8020", "season.phase_weeks", 3, "3e1c6d291f", "F7 phase weeks outside the method"),
    Known("8020", "season.ramp", 3, "f872ee33f6", "F8 ramp above [recent] max_ramp"),
    Known("8020", "season.recovery", 3, "dfc0bf0c0e", "F1 the rhythm restarts at each phase"),
    Known("8020", "week.complete", 1, "740fb95a8d", "F3 pattern sessions dropped"),
    Known("8020", "week.hours", 31, "c53493a3af", "F3 week hours off the target"),
    Known("8020", "workout.variety", 28, "bfefc92ae8", "F13 identical key sessions"),
    # block
    Known("block", "input.named", 3, "d3dc041bb9", "F2 hours/taper outside the method, not named"),
    Known("block", "intensity.split", 21, "092d1000f7", "F11 top intensity outside the tolerance"),
    Known(
        "block", "long.reaches_distance", 1, "4cab51ed27", "F6 long sessions short of the KB target"
    ),
    Known("block", "prefs.honoured", 3, "3f11145e32", "F12 day/time preference not kept"),
    Known("block", "season.phase_weeks", 5, "e0827de231", "F7 phase weeks outside the method"),
    Known("block", "season.ramp", 21, "a199b0e4a4", "F8 ramp above [recent] max_ramp"),
    Known("block", "week.complete", 2, "7639d34b37", "F3 pattern sessions dropped"),
    Known("block", "week.hours", 23, "a3c1e78ed5", "F3 week hours off the target"),
    Known("block", "workout.progression", 5, "a9d6364070", "F13 no progression over the phase"),
    # coggan
    Known("coggan", "input.named", 3, "e341fb5595", "F2 hours/taper outside the method, not named"),
    Known("coggan", "intensity.split", 20, "4ba1ddb2e8", "F11 top intensity outside the tolerance"),
    Known(
        "coggan",
        "long.reaches_distance",
        2,
        "fb14c27ffd",
        "F6 long sessions short of the KB target",
    ),
    Known("coggan", "prefs.honoured", 2, "960e88ff19", "F12 day/time preference not kept"),
    Known("coggan", "season.phase_weeks", 4, "2c7f33ece8", "F7 phase weeks outside the method"),
    Known("coggan", "season.ramp", 2, "1c5a256a76", "F8 ramp above [recent] max_ramp"),
    Known("coggan", "season.recovery", 17, "9b0d56d00d", "F1 the rhythm restarts at each phase"),
    Known("coggan", "session.limits", 1, "6452642ac8", "F12 day preference not kept"),
    Known("coggan", "week.complete", 2, "cb9808983b", "F3 pattern sessions dropped"),
    Known("coggan", "week.hours", 20, "fd24619b73", "F3 week hours off the target"),
    Known("coggan", "workout.variety", 18, "ddc27e8d4e", "F13 identical key sessions"),
    # css
    Known("css", "input.named", 3, "d349c4e315", "F2 hours/taper outside the method, not named"),
    Known("css", "intensity.split", 20, "17a07b5405", "F11 top intensity outside the tolerance"),
    Known(
        "css", "long.reaches_distance", 3, "ea5b3e96c6", "F6 long sessions short of the KB target"
    ),
    Known("css", "prefs.honoured", 1, "bac037f01c", "F12 day/time preference not kept"),
    Known(
        "css",
        "race.week_load",
        1,
        "a7d478f575",
        "F36 B race eve heavier than a normal day (fails on main too; #339 matrix)",
    ),
    Known("css", "season.phase_weeks", 3, "74d5787685", "F7 phase weeks outside the method"),
    Known("css", "season.ramp", 1, "bac037f01c", "F8 ramp above [recent] max_ramp"),
    Known("css", "season.recovery", 20, "d07af0ea0b", "F1 the rhythm restarts at each phase"),
    Known("css", "week.complete", 2, "62305f716a", "F3 pattern sessions dropped"),
    Known("css", "week.hours", 23, "5f77c3c5f8", "F3 week hours off the target"),
    Known("css", "workout.progression", 1, "941caeabac", "F13 no progression over the phase"),
    Known("css", "workout.variety", 18, "b06df3716f", "F13 identical key sessions"),
    # daniels
    Known(
        "daniels", "input.named", 3, "7fba7a44ba", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "daniels",
        "long.reaches_distance",
        3,
        "7771de2063",
        "F6 long sessions short of the KB target",
    ),
    Known("daniels", "season.phase_weeks", 2, "28a6798e81", "F7 phase weeks outside the method"),
    Known("daniels", "season.recovery", 23, "88af65525b", "F1 the rhythm restarts at each phase"),
    Known("daniels", "session.limits", 1, "5842be38fa", "F12 day preference not kept"),
    Known("daniels", "week.complete", 1, "4e0fff02d8", "F3 pattern sessions dropped"),
    Known("daniels", "week.hours", 24, "03b7652027", "F3 week hours off the target"),
    Known(
        "daniels", "workout.adds_up", 19, "774e56adb5", "F14 name states the effort, not the length"
    ),
    Known("daniels", "workout.variety", 2, "c25f903b51", "F13 identical key sessions"),
    # friel
    Known("friel", "input.named", 3, "3eafd1bbf4", "F2 hours/taper outside the method, not named"),
    Known("friel", "intensity.split", 9, "1d5a74856b", "F11 top intensity outside the tolerance"),
    Known(
        "friel", "long.reaches_distance", 2, "d236cd38d9", "F6 long sessions short of the KB target"
    ),
    Known(
        "friel",
        "race.week_load",
        1,
        "e0a92b2dcd",
        "F36 B race eve heavier than a normal day (fails on main too; #339 matrix)",
    ),
    Known("friel", "season.phase_weeks", 5, "12fc6cbdea", "F7 phase weeks outside the method"),
    Known("friel", "season.ramp", 2, "8bd725bea4", "F8 ramp above [recent] max_ramp"),
    Known("friel", "season.recovery", 29, "f71b428629", "F1 the rhythm restarts at each phase"),
    Known("friel", "week.complete", 1, "e66ececab3", "F3 pattern sessions dropped"),
    Known("friel", "week.hours", 31, "129073a7d9", "F3 week hours off the target"),
    Known("friel", "workout.variety", 28, "c5de5ed5c8", "F13 identical key sessions"),
    # hansons
    Known(
        "hansons", "input.named", 3, "a67822abd8", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "hansons",
        "long.reaches_distance",
        5,
        "0e1f774df0",
        "F6 long sessions short of the KB target",
    ),
    Known("hansons", "prefs.honoured", 1, "3444dec9d4", "F12 day/time preference not kept"),
    Known(
        "hansons",
        "race.week_load",
        1,
        "647e48e614",
        "F36 B race eve heavier than a normal day (fails on main too; #339 matrix)",
    ),
    Known("hansons", "season.phase_weeks", 5, "5786ac6637", "F7 phase weeks outside the method"),
    Known("hansons", "season.recovery", 2, "a18aaf2b5d", "F1 the rhythm restarts at each phase"),
    Known("hansons", "session.limits", 2, "6139b7dab3", "F12 day preference not kept"),
    Known("hansons", "week.complete", 6, "d188f259cb", "F3 pattern sessions dropped"),
    Known("hansons", "week.hours", 15, "ea2efa746c", "F3 week hours off the target"),
    Known("hansons", "workout.variety", 2, "a18aaf2b5d", "F13 identical key sessions"),
    # lydiard
    Known(
        "lydiard", "input.named", 3, "65e17c2186", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "lydiard", "intensity.split", 14, "b6ba1b47a1", "F11 top intensity outside the tolerance"
    ),
    Known(
        "lydiard",
        "long.reaches_distance",
        3,
        "94faea5b80",
        "F6 long sessions short of the KB target",
    ),
    Known("lydiard", "prefs.honoured", 3, "e80afd7a0a", "F12 day/time preference not kept"),
    Known("lydiard", "season.phase_weeks", 23, "24b599d3b6", "F7 phase weeks outside the method"),
    Known("lydiard", "season.recovery", 3, "b62249dc95", "F1 the rhythm restarts at each phase"),
    Known("lydiard", "week.complete", 21, "de1f275c59", "F3 pattern sessions dropped"),
    Known("lydiard", "week.hours", 24, "d14212cccc", "F3 week hours off the target"),
    Known(
        "lydiard", "workout.adds_up", 21, "023a37125c", "F14 name states the effort, not the length"
    ),
    Known("lydiard", "workout.variety", 4, "022088fe4c", "F13 identical key sessions"),
    # maf
    Known("maf", "input.named", 3, "94ee62e350", "F2 hours/taper outside the method, not named"),
    Known(
        "maf", "long.reaches_distance", 6, "605d8a7b67", "F6 long sessions short of the KB target"
    ),
    Known("maf", "prefs.honoured", 1, "1d15d13c07", "F12 day/time preference not kept"),
    Known("maf", "season.phase_weeks", 5, "eb948986e6", "F7 phase weeks outside the method"),
    Known("maf", "season.ramp", 5, "c89c93d5b6", "F8 ramp above [recent] max_ramp"),
    Known("maf", "season.recovery", 21, "d58a40f4f3", "F1 the rhythm restarts at each phase"),
    Known("maf", "session.limits", 1, "aa94d0e8f7", "F12 day preference not kept"),
    Known("maf", "week.hours", 25, "1967a9f273", "F3 week hours off the target"),
    Known("maf", "workout.variety", 5, "dbb0e0b17e", "F13 identical key sessions"),
    # norwegian
    Known(
        "norwegian", "input.named", 3, "521e8fe174", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "norwegian", "intensity.split", 25, "3a358894bc", "F11 top intensity outside the tolerance"
    ),
    Known(
        "norwegian",
        "long.reaches_distance",
        3,
        "78ae62c952",
        "F6 long sessions short of the KB target",
    ),
    Known("norwegian", "prefs.honoured", 2, "b6362ee9cf", "F12 day/time preference not kept"),
    Known("norwegian", "season.phase_weeks", 4, "de895c818a", "F7 phase weeks outside the method"),
    Known("norwegian", "season.ramp", 4, "5fc213baa5", "F8 ramp above [recent] max_ramp"),
    Known("norwegian", "season.recovery", 20, "e4aec249d7", "F1 the rhythm restarts at each phase"),
    Known("norwegian", "week.complete", 14, "864fec9a26", "F3 pattern sessions dropped"),
    Known("norwegian", "week.hours", 25, "3a358894bc", "F3 week hours off the target"),
    Known("norwegian", "workout.variety", 24, "7c08a2cdc5", "F13 identical key sessions"),
    # pfitzinger
    Known(
        "pfitzinger", "input.named", 3, "2e8201cc2d", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pfitzinger", "intensity.split", 13, "d469fb65cc", "F11 top intensity outside the tolerance"
    ),
    Known(
        "pfitzinger",
        "long.reaches_distance",
        2,
        "13caff143f",
        "F6 long sessions short of the KB target",
    ),
    Known("pfitzinger", "prefs.honoured", 1, "cddd1bcbbd", "F12 day/time preference not kept"),
    Known("pfitzinger", "revise.local", 1, "93b20c3600", "F15 an event changes other weeks"),
    Known(
        "pfitzinger", "season.phase_weeks", 12, "b5fe435487", "F7 phase weeks outside the method"
    ),
    Known("pfitzinger", "season.recovery", 9, "696d97ae71", "F1 the rhythm restarts at each phase"),
    Known("pfitzinger", "session.limits", 1, "4caeaa6a6f", "F12 day preference not kept"),
    Known("pfitzinger", "week.complete", 2, "8d0c2836ea", "F3 pattern sessions dropped"),
    Known("pfitzinger", "week.hours", 15, "d352cd0afb", "F3 week hours off the target"),
    Known(
        "pfitzinger",
        "workout.adds_up",
        1,
        "ecc9293892",
        "F14 name states the effort, not the length",
    ),
    Known(
        "pfitzinger", "workout.progression", 1, "4caeaa6a6f", "F13 no progression over the phase"
    ),
    Known("pfitzinger", "workout.variety", 8, "de40ca7195", "F13 identical key sessions"),
    # polarised
    Known(
        "polarised", "input.named", 3, "4286233efc", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "polarised", "intensity.split", 30, "9f4a3556bf", "F11 top intensity outside the tolerance"
    ),
    Known(
        "polarised",
        "long.reaches_distance",
        4,
        "eee6808009",
        "F6 long sessions short of the KB target",
    ),
    Known("polarised", "prefs.honoured", 4, "b7b576d2c7", "F12 day/time preference not kept"),
    Known("polarised", "season.phase_weeks", 5, "ed3c0a715f", "F7 phase weeks outside the method"),
    Known("polarised", "season.ramp", 3, "c387a7374e", "F8 ramp above [recent] max_ramp"),
    Known("polarised", "season.recovery", 27, "70e4feab20", "F1 the rhythm restarts at each phase"),
    Known("polarised", "season.taper", 1, "cfad068e2b", "taper weeks differ from the method"),
    Known("polarised", "session.limits", 1, "7e8d3c4c78", "F12 day preference not kept"),
    Known("polarised", "week.complete", 4, "f7adf6d679", "F3 pattern sessions dropped"),
    Known("polarised", "week.hours", 31, "fed28bff1d", "F3 week hours off the target"),
    Known("polarised", "workout.progression", 4, "05708d3995", "F13 no progression over the phase"),
    Known("polarised", "workout.variety", 28, "92a87fdb09", "F13 identical key sessions"),
    # pyramidal
    Known(
        "pyramidal", "input.named", 3, "a3e7905ffb", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pyramidal", "intensity.split", 31, "656fc202d9", "F11 top intensity outside the tolerance"
    ),
    Known(
        "pyramidal",
        "long.reaches_distance",
        3,
        "20c7825b69",
        "F6 long sessions short of the KB target",
    ),
    Known("pyramidal", "prefs.honoured", 1, "e0b923e851", "F12 day/time preference not kept"),
    Known("pyramidal", "season.phase_weeks", 5, "b8b0ec8511", "F7 phase weeks outside the method"),
    Known("pyramidal", "season.ramp", 3, "2dba9a17eb", "F8 ramp above [recent] max_ramp"),
    Known("pyramidal", "season.recovery", 29, "dd186af5bb", "F1 the rhythm restarts at each phase"),
    Known("pyramidal", "season.taper", 1, "e36b692b46", "taper weeks differ from the method"),
    Known("pyramidal", "week.complete", 1, "e0b923e851", "F3 pattern sessions dropped"),
    Known("pyramidal", "week.hours", 32, "f8a8fe096a", "F3 week hours off the target"),
    Known("pyramidal", "workout.progression", 1, "e0b923e851", "F13 no progression over the phase"),
    Known("pyramidal", "workout.variety", 28, "81f5686233", "F13 identical key sessions"),
    # reverse
    Known(
        "reverse", "input.named", 3, "c1cec6f43e", "F2 hours/taper outside the method, not named"
    ),
    Known("reverse", "intensity.split", 6, "4546c69228", "F11 top intensity outside the tolerance"),
    Known(
        "reverse",
        "long.reaches_distance",
        6,
        "f2e759ece5",
        "F6 long sessions short of the KB target",
    ),
    Known("reverse", "prefs.honoured", 1, "67a7ce2da1", "F12 day/time preference not kept"),
    Known("reverse", "season.phase_weeks", 4, "12f1660549", "F7 phase weeks outside the method"),
    Known("reverse", "season.ramp", 3, "1c2107ecbd", "F8 ramp above [recent] max_ramp"),
    Known("reverse", "season.recovery", 4, "e701acfa35", "F1 the rhythm restarts at each phase"),
    Known("reverse", "session.limits", 1, "67a7ce2da1", "F12 day preference not kept"),
    Known("reverse", "week.complete", 2, "c7790a2d63", "F3 pattern sessions dropped"),
    Known("reverse", "week.hours", 19, "3f92066d38", "F3 week hours off the target"),
    Known("reverse", "workout.variety", 15, "c7c20a0479", "F13 identical key sessions"),
    # stayfit
    Known(
        "stayfit", "input.named", 3, "75f86c6085", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "stayfit", "intensity.split", 12, "72c408d699", "F11 top intensity outside the tolerance"
    ),
    Known(
        "stayfit",
        "long.reaches_distance",
        5,
        "2f2b736c15",
        "F6 long sessions short of the KB target",
    ),
    Known("stayfit", "prefs.honoured", 3, "c44dbe5d27", "F12 day/time preference not kept"),
    Known("stayfit", "revise.local", 1, "0cab55a4f9", "F15 an event changes other weeks"),
    Known("stayfit", "season.phase_weeks", 5, "f0eafd6114", "F7 phase weeks outside the method"),
    Known("stayfit", "season.ramp", 4, "dd55eeeb7b", "F8 ramp above [recent] max_ramp"),
    Known("stayfit", "week.hours", 32, "38d703438d", "F3 week hours off the target"),
    Known("stayfit", "workout.progression", 1, "da717e93b3", "F13 no progression over the phase"),
    Known("stayfit", "workout.variety", 23, "05f26386de", "F13 identical key sessions"),
]

# The knowledge base's own findings on the seed texts: (invariant, where). Evidence grades
# that differ between article and block, a triathlon method without a pattern for each of
# its sports, and method keys the builder does not read.
KNOWN_KB: set[tuple[str, str]] = {
    ("kb.evidence_grade", "method-8020"),
    ("kb.evidence_grade", "method-block"),
    ("kb.evidence_grade", "method-hansons"),
    ("kb.evidence_grade", "method-lydiard"),
    ("kb.evidence_grade", "method-maf"),
    ("kb.evidence_grade", "method-pfitzinger"),
    ("kb.evidence_grade", "method-polarised"),
    ("kb.evidence_grade", "method-pyramidal"),
    ("kb.pattern_covers_sports", "method-css triathlon"),
    ("kb.pattern_covers_sports", "method-daniels triathlon"),
    ("kb.pattern_covers_sports", "method-lydiard triathlon"),
    ("kb.unread_keys", "method-8020"),
    ("kb.unread_keys", "method-block"),
    ("kb.unread_keys", "method-daniels"),
    ("kb.unread_keys", "method-lydiard"),
    ("kb.unread_keys", "method-maf"),
    ("kb.unread_keys", "method-norwegian"),
    ("kb.unread_keys", "method-pfitzinger"),
    ("kb.unread_keys", "method-polarised"),
    ("kb.unread_keys", "method-reverse"),
}


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    where = tmp_path_factory.mktemp("audit")
    with plan_audit.fresh_install(where, missing=SYNTHETIC) as rt:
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


def test_the_replan_tool_and_the_plan_checks_hold_on_a_stored_plan(audit) -> None:
    """#290 re-audit: a season applied, then the plan checks on it and the replan tool (preview,
    apply from a day, undo, apply again) keep the replan invariants."""
    case = next(c for c in FAST if c.revise and c.weeks >= 6)
    season, refused, error = plan_audit.build(audit, case)
    assert season is not None, refused or error
    with plan_audit.copy_of(audit) as other:
        found = plan_invariants.check_revisions(other, case, season)
    replan = {f.invariant for f in found if f.invariant.startswith(("replan.", "revise.checks"))}
    assert replan == set()
    for ident in ("revise.checks_run", "replan.runs", "replan.preview_dry", "replan.from_day"):
        assert ident in plan_invariants.INVARIANTS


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


def test_a_method_added_does_not_redraw_the_sample_of_the_others() -> None:
    """The full set draws per method: with one method more in the definitions, the other
    methods keep the cases they had (a new method must not make every known failure of the
    weekly full run obsolete)."""
    fewer = {m: d for m, d in DEFS.items() if m != METHODS[-1]}
    assert METHODS[-1] not in plan_audit.season_methods(fewer)
    others = [m for m in METHODS if m != METHODS[-1]]
    before = {c.id for c in plan_audit.full(fewer, sample=60)}
    fast = {c.id for c in plan_audit.fast(DEFS)}
    drawn = {c.id for c in plan_audit.full(DEFS, sample=60) if c.method in others} - fast
    assert drawn and drawn <= before


def test_a_case_reads_as_valid_builder_settings() -> None:
    from vibesynergy.query import plan_builder

    for case in FAST:
        if not case.expect or case.expect == ("short",):
            plan_builder.validate(case.settings())


# --- property-based: random, reproducible input; the invariants that must always hold ------

# ``plan_audit.ALWAYS``: the invariants no input may break, even before phase B.
ALWAYS = plan_audit.ALWAYS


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
