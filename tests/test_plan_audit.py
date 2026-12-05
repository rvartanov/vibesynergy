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
from test_long_sessions import KEY_LIMITS, LIMITS, SPLIT
from test_plan_methods import DOCS, _additions
from test_race_blocks import BLOCKS, SEASON
from test_recent_start import RECENT

from vibesynergy.query import plan_audit, plan_invariants, plan_methods, workout_method

SEASON_METHOD = SPLIT + LIMITS + KEY_LIMITS + SEASON + BLOCKS + RECENT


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


# KNOWN_FAILURES: the failures of phase A, to be fixed in phase B (#290). One line per method
# and invariant; the note starts with the cause (F1, F2, ...) as the phase A findings group
# them. Remove or update a line when a fix lands.
KNOWN_FAILURES: list[Known] = [
    # 8020
    Known("8020", "input.named", 3, "7e1839d469", "F2 hours/taper outside the method, not named"),
    Known("8020", "intensity.split", 31, "dbbdfbe9c7", "F11 top intensity outside the tolerance"),
    Known(
        "8020", "long.reaches_distance", 2, "e40b214828", "F6 long sessions short of the KB target"
    ),
    Known(
        "8020",
        "prefs.max_per_day",
        1,
        "184c0c0e56",
        "F29 at most sessions a day not kept and not named (#338)",
    ),
    Known("8020", "season.phase_weeks", 6, "9f631305b0", "F7 phase weeks outside the method"),
    Known("8020", "season.ramp", 4, "8043d867c6", "F8 ramp above [recent] max_ramp"),
    Known("8020", "season.recovery", 7, "d5a911218f", "F1 the rhythm restarts at each phase"),
    Known("8020", "week.complete", 3, "0ea7181623", "F3 pattern sessions dropped"),
    Known("8020", "week.hours", 32, "c9fc89309c", "F3 week hours off the target"),
    Known("8020", "workout.progression", 1, "9bf45ff69c", "F13 no progression over the phase"),
    Known("8020", "workout.variety", 29, "592a61968f", "F13 identical key sessions"),
    # block
    Known("block", "input.named", 3, "f381b0b91a", "F2 hours/taper outside the method, not named"),
    Known("block", "intensity.split", 22, "9d3f31a0ac", "F11 top intensity outside the tolerance"),
    Known("block", "prefs.honoured", 1, "e5e51f2d73", "F12 day/time preference not kept"),
    Known(
        "block",
        "prefs.max_per_day",
        2,
        "e0e25b0e80",
        "F29 at most sessions a day not kept and not named (#338)",
    ),
    Known("block", "season.phase_weeks", 5, "9b69a582d3", "F7 phase weeks outside the method"),
    Known("block", "season.ramp", 22, "5186729538", "F8 ramp above [recent] max_ramp"),
    Known("block", "week.complete", 4, "e2b35111f9", "F3 pattern sessions dropped"),
    Known("block", "week.hours", 24, "0e4a4ae545", "F3 week hours off the target"),
    Known("block", "workout.progression", 4, "15e30a6270", "F13 no progression over the phase"),
    # coggan
    Known("coggan", "input.named", 3, "7a1ea737c7", "F2 hours/taper outside the method, not named"),
    Known("coggan", "intensity.split", 21, "e338833fd6", "F11 top intensity outside the tolerance"),
    Known("coggan", "long.reaches_distance", 2, "080d60ad38", "F12 day preference not kept"),
    Known(
        "coggan",
        "prefs.max_per_day",
        1,
        "8158ad27c1",
        "F29 at most sessions a day not kept and not named (#338)",
    ),
    Known("coggan", "season.phase_weeks", 6, "3218c2cf14", "F7 phase weeks outside the method"),
    Known("coggan", "season.ramp", 2, "5a017ec8af", "F8 ramp above [recent] max_ramp"),
    Known("coggan", "season.recovery", 20, "05b7f90fe2", "F1 the rhythm restarts at each phase"),
    Known("coggan", "week.complete", 8, "165e7ef85e", "F3 pattern sessions dropped"),
    Known("coggan", "week.hours", 21, "cf0170c178", "F3 week hours off the target"),
    Known("coggan", "workout.progression", 1, "78f97b55c9", "F13 no progression over the phase"),
    Known("coggan", "workout.variety", 20, "9f029435da", "F13 identical key sessions"),
    # css
    Known("css", "input.named", 3, "f83f768077", "F2 hours/taper outside the method, not named"),
    Known("css", "intensity.split", 23, "199c9acbf3", "F11 top intensity outside the tolerance"),
    Known(
        "css", "long.reaches_distance", 3, "ba5f83dcf9", "F6 long sessions short of the KB target"
    ),
    Known("css", "prefs.honoured", 2, "19a6251c44", "F12 day/time preference not kept"),
    Known("css", "season.phase_weeks", 6, "99c66d6ad8", "F7 phase weeks outside the method"),
    Known("css", "season.ramp", 3, "1f11de7753", "F8 ramp above [recent] max_ramp"),
    Known("css", "season.recovery", 21, "0c0e2b9276", "F1 the rhythm restarts at each phase"),
    Known("css", "week.hours", 25, "946d2f048b", "F3 week hours off the target"),
    Known("css", "workout.progression", 1, "9e344858b8", "F13 no progression over the phase"),
    Known("css", "workout.variety", 18, "894ad04be2", "F13 identical key sessions"),
    # daniels
    Known(
        "daniels", "input.named", 3, "84ddac95a0", "F2 hours/taper outside the method, not named"
    ),
    Known("daniels", "long.reaches_distance", 2, "cfdebe3550", "F12 day preference not kept"),
    Known("daniels", "season.phase_weeks", 6, "a3cbda11e5", "F7 phase weeks outside the method"),
    Known("daniels", "season.ramp", 2, "5f6a57f35b", "F8 ramp above [recent] max_ramp"),
    Known("daniels", "season.recovery", 25, "2a587f4a3b", "F1 the rhythm restarts at each phase"),
    Known("daniels", "session.limits", 2, "c7f3630e29", "F12 day preference not kept"),
    Known("daniels", "week.complete", 17, "191bddca89", "F12 day preference not kept"),
    Known("daniels", "week.hours", 25, "965e1d43e1", "F3 week hours off the target"),
    Known(
        "daniels", "workout.adds_up", 19, "f805008311", "F14 name states the effort, not the length"
    ),
    Known("daniels", "workout.progression", 1, "c74662816b", "F13 no progression over the phase"),
    Known("daniels", "workout.variety", 5, "3af3ac868e", "F13 identical key sessions"),
    # friel
    Known("friel", "input.named", 3, "b2b71aee68", "F2 hours/taper outside the method, not named"),
    Known("friel", "intensity.split", 9, "634ef9bcf2", "F11 top intensity outside the tolerance"),
    Known("friel", "prefs.honoured", 4, "883e163ce1", "F12 day/time preference not kept"),
    Known("friel", "season.phase_weeks", 6, "30bdf8b965", "F7 phase weeks outside the method"),
    Known("friel", "season.ramp", 2, "36f248e404", "F8 ramp above [recent] max_ramp"),
    Known("friel", "season.recovery", 30, "c4f5a3d892", "F1 the rhythm restarts at each phase"),
    Known("friel", "week.hours", 32, "9d0fdf0716", "F3 week hours off the target"),
    Known("friel", "workout.variety", 29, "ec50b0cb48", "F13 identical key sessions"),
    # hansons
    Known(
        "hansons", "input.named", 3, "93eacb06b9", "F2 hours/taper outside the method, not named"
    ),
    Known("hansons", "long.reaches_distance", 3, "ee732f891b", "F12 day preference not kept"),
    Known("hansons", "prefs.honoured", 2, "bb9b61b4d8", "F12 day preference not kept"),
    Known(
        "hansons",
        "prefs.max_per_day",
        1,
        "795c71c39e",
        "F29 at most sessions a day not kept and not named (#338)",
    ),
    Known("hansons", "season.phase_weeks", 7, "0da6bf3454", "F7 phase weeks outside the method"),
    Known("hansons", "season.recovery", 2, "985c94e17c", "F1 the rhythm restarts at each phase"),
    Known("hansons", "session.limits", 1, "cf1dfd933a", "F12 day preference not kept"),
    Known("hansons", "week.complete", 5, "f6813aa302", "F12 day preference not kept"),
    Known("hansons", "week.hours", 15, "7071217497", "F3 week hours off the target"),
    Known("hansons", "workout.progression", 2, "5898c3008c", "F13 no progression over the phase"),
    Known("hansons", "workout.variety", 1, "ef0d14c1c3", "F13 identical key sessions"),
    # lydiard
    Known(
        "lydiard", "input.named", 3, "6de240aa62", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "lydiard", "intensity.split", 15, "d76b94fefc", "F11 top intensity outside the tolerance"
    ),
    Known("lydiard", "long.reaches_distance", 2, "18eeed63b2", "F12 day preference not kept"),
    Known("lydiard", "prefs.honoured", 1, "91dd26e394", "F12 day/time preference not kept"),
    Known("lydiard", "season.phase_weeks", 24, "47af5b23ed", "F7 phase weeks outside the method"),
    Known("lydiard", "season.ramp", 1, "f9672e4211", "F8 ramp above [recent] max_ramp"),
    Known("lydiard", "season.recovery", 2, "9b2289ce58", "F1 the rhythm restarts at each phase"),
    Known("lydiard", "week.complete", 21, "deb97f3a42", "F12 day preference not kept"),
    Known("lydiard", "week.hours", 25, "b1593d3de1", "F3 week hours off the target"),
    Known(
        "lydiard", "workout.adds_up", 22, "9f97aaa9b0", "F14 name states the effort, not the length"
    ),
    Known("lydiard", "workout.variety", 4, "9a2350b656", "F13 identical key sessions"),
    # maf
    Known("maf", "input.named", 3, "3e04e9ccce", "F2 hours/taper outside the method, not named"),
    Known(
        "maf", "long.reaches_distance", 3, "af8860f466", "F6 long sessions short of the KB target"
    ),
    Known(
        "maf",
        "prefs.max_per_day",
        1,
        "0445ea1f59",
        "F29 at most sessions a day not kept and not named (#338)",
    ),
    Known("maf", "season.phase_weeks", 4, "aab6fce47b", "F7 phase weeks outside the method"),
    Known("maf", "season.ramp", 5, "c6f5bae9dc", "F8 ramp above [recent] max_ramp"),
    Known("maf", "season.recovery", 23, "28b086c019", "F1 the rhythm restarts at each phase"),
    Known("maf", "session.limits", 2, "62ed59b54d", "F12 day preference not kept"),
    Known("maf", "week.complete", 1, "4763c5835c", "F3 pattern sessions dropped"),
    Known("maf", "week.hours", 26, "77ee2639cb", "F3 week hours off the target"),
    Known("maf", "workout.variety", 6, "b36270b3c6", "F13 identical key sessions"),
    # norwegian
    Known(
        "norwegian", "input.named", 3, "6155a88d98", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "norwegian", "intensity.split", 26, "50c174ad90", "F11 top intensity outside the tolerance"
    ),
    Known("norwegian", "long.reaches_distance", 3, "41d6e0aca9", "F12 day preference not kept"),
    Known("norwegian", "prefs.honoured", 2, "511b83e29c", "F12 day/time preference not kept"),
    Known(
        "norwegian",
        "prefs.max_per_day",
        1,
        "02c6282b78",
        "F29 at most sessions a day not kept and not named (#338)",
    ),
    Known("norwegian", "season.phase_weeks", 5, "350d1b643b", "F7 phase weeks outside the method"),
    Known("norwegian", "season.ramp", 2, "4ef5effb16", "F8 ramp above [recent] max_ramp"),
    Known("norwegian", "season.recovery", 24, "7c7c9a8a5b", "F1 the rhythm restarts at each phase"),
    Known("norwegian", "week.complete", 16, "a3b713923f", "F12 day preference not kept"),
    Known("norwegian", "week.hours", 26, "50c174ad90", "F3 week hours off the target"),
    Known("norwegian", "workout.variety", 24, "1fc3447db0", "F13 identical key sessions"),
    # pfitzinger
    Known(
        "pfitzinger", "input.named", 3, "9bc2863406", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pfitzinger", "intensity.split", 13, "b06f10a5ba", "F11 top intensity outside the tolerance"
    ),
    Known("pfitzinger", "prefs.honoured", 2, "e72b7d055d", "F12 day preference not kept"),
    Known("pfitzinger", "revise.local", 1, "c46ec76439", "F15 an event changes other weeks"),
    Known(
        "pfitzinger", "season.phase_weeks", 11, "bc58d6143c", "F7 phase weeks outside the method"
    ),
    Known(
        "pfitzinger", "season.recovery", 12, "cfb5ad95bc", "F1 the rhythm restarts at each phase"
    ),
    Known("pfitzinger", "week.complete", 2, "ba8d4f0d0e", "F3 pattern sessions dropped"),
    Known("pfitzinger", "week.hours", 16, "a512d7ff36", "F3 week hours off the target"),
    Known("pfitzinger", "workout.adds_up", 1, "00eac42c71", "F12 day preference not kept"),
    Known(
        "pfitzinger", "workout.progression", 1, "84581a9aec", "F13 no progression over the phase"
    ),
    Known("pfitzinger", "workout.variety", 9, "5f9edfb2a8", "F13 identical key sessions"),
    # polarised
    Known(
        "polarised", "input.named", 3, "8f857bd672", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "polarised", "intensity.split", 31, "ac4b142741", "F11 top intensity outside the tolerance"
    ),
    Known("polarised", "long.reaches_distance", 3, "aa760e180a", "F12 day preference not kept"),
    Known("polarised", "prefs.honoured", 3, "147d855c66", "F12 day/time preference not kept"),
    Known(
        "polarised",
        "prefs.max_per_day",
        1,
        "6618c6c9c6",
        "F29 at most sessions a day not kept and not named (#338)",
    ),
    Known("polarised", "season.phase_weeks", 4, "2dd7ca60bf", "F7 phase weeks outside the method"),
    Known("polarised", "season.ramp", 4, "54767d3263", "F8 ramp above [recent] max_ramp"),
    Known("polarised", "season.recovery", 28, "bf5794eef7", "F1 the rhythm restarts at each phase"),
    Known("polarised", "season.taper", 1, "d8ba1237a2", "F16 taper volume off the method share"),
    Known("polarised", "week.complete", 9, "c3f3c12ec2", "F12 day preference not kept"),
    Known("polarised", "week.hours", 31, "1d3c274c47", "F3 week hours off the target"),
    Known("polarised", "workout.progression", 3, "39bb3008c8", "F13 no progression over the phase"),
    Known("polarised", "workout.variety", 28, "6475ef8d34", "F13 identical key sessions"),
    # pyramidal
    Known(
        "pyramidal", "input.named", 3, "0589b8dba0", "F2 hours/taper outside the method, not named"
    ),
    Known(
        "pyramidal", "intensity.split", 33, "e04453bdb6", "F11 top intensity outside the tolerance"
    ),
    Known("pyramidal", "long.reaches_distance", 4, "7a8bbbb30a", "F12 day preference not kept"),
    Known("pyramidal", "prefs.honoured", 4, "acb785ccee", "F12 day/time preference not kept"),
    Known("pyramidal", "season.phase_weeks", 6, "ad6924f145", "F7 phase weeks outside the method"),
    Known("pyramidal", "season.ramp", 3, "762cdec05d", "F8 ramp above [recent] max_ramp"),
    Known("pyramidal", "season.recovery", 28, "1c6453fc65", "F1 the rhythm restarts at each phase"),
    Known("pyramidal", "session.limits", 1, "52205f6ad4", "F12 day preference not kept"),
    Known("pyramidal", "week.complete", 2, "a9ef2498a7", "F3 pattern sessions dropped"),
    Known("pyramidal", "week.hours", 34, "0b5a8d01cd", "F3 week hours off the target"),
    Known("pyramidal", "workout.variety", 30, "8d16ba59c2", "F13 identical key sessions"),
    # reverse
    Known(
        "reverse", "input.named", 3, "2817f14b46", "F2 hours/taper outside the method, not named"
    ),
    Known("reverse", "intensity.split", 4, "de17c2ca70", "F11 top intensity outside the tolerance"),
    Known("reverse", "long.reaches_distance", 6, "76e3761ba0", "F12 day preference not kept"),
    Known("reverse", "prefs.honoured", 1, "ef3f7f77b6", "F12 day preference not kept"),
    Known("reverse", "season.phase_weeks", 4, "d145bffcde", "F7 phase weeks outside the method"),
    Known("reverse", "season.ramp", 3, "45dd81b90f", "F8 ramp above [recent] max_ramp"),
    Known("reverse", "season.recovery", 4, "3ff98d3cd9", "F1 the rhythm restarts at each phase"),
    Known("reverse", "session.limits", 1, "310e2e6c53", "F12 day preference not kept"),
    Known("reverse", "week.complete", 4, "d145bffcde", "F3 pattern sessions dropped"),
    Known("reverse", "week.hours", 20, "43d9a45b88", "F3 week hours off the target"),
    Known("reverse", "workout.variety", 17, "55d12edafb", "F13 identical key sessions"),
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
# that holds something, a workout that leans on another one, does not read back, has a step
# without a length (#290 F5) or a target the watch cannot take, and a long session that
# jumps more than the KB's step or stays under the KB's build-up without a note (#290 F20).
ALWAYS = (
    "season.builds",
    "season.deterministic",
    "days.rest",
    "race.day_free",
    "fixed.optional_empty",
    "workout.self_contained",
    "workout.parses",
    "workout.step_length",
    "workout.targets",
    "long.step",
    "long.grow_start",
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
